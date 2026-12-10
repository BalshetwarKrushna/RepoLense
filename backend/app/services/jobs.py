"""Background analysis jobs stored in SQLite."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.security import ValidationError, validate_github_url
from app.database import get_session_factory
from app.models import AnalysisJob, Repository, Snapshot
from app.services.engine import AnalysisCancelled, AnalysisError, analyze_tree, prepare_github
from app.services.search_index import index_repository

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="repolense")
_cancel: dict[int, threading.Event] = {}
_lock = threading.Lock()


def start_github_analysis(db: Session, url: str, branch: str | None) -> tuple[Repository, AnalysisJob]:
    spec = validate_github_url(url, branch)
    repository = db.scalar(select(Repository).where(Repository.url == spec["url"], Repository.branch == (spec["branch"] or "")))
    if repository is None:
        repository = Repository(
            name=spec["repo"],
            owner=spec["owner"],
            url=spec["url"],
            branch=spec["branch"] or "",
            source_kind="github",
            status="queued",
        )
        db.add(repository)
        db.flush()
    if _running(db, repository.id):
        raise ValidationError("An analysis is already running for this repository.")
    repository.local_path = str(Path(get_settings().workspace_dir) / str(repository.id) / "repo")
    job = AnalysisJob(repository_id=repository.id, status="queued", stage="queued", message="Waiting to start")
    db.add(job)
    db.commit()
    db.refresh(job)
    _submit(job.id, repository.id, "github", spec["url"], spec["branch"])
    return repository, job


def start_sample_analysis(db: Session, sample_name: str) -> tuple[Repository, AnalysisJob]:
    sample = _sample_path(sample_name)
    repository = db.scalar(select(Repository).where(Repository.url == f"sample://{sample_name}"))
    if repository is None:
        repository = Repository(
            name=sample_name,
            owner="sample",
            url=f"sample://{sample_name}",
            branch="local",
            source_kind="sample",
            status="queued",
        )
        db.add(repository)
        db.flush()
    if _running(db, repository.id):
        raise ValidationError("An analysis is already running for this sample.")
    repository.local_path = str(sample)
    job = AnalysisJob(repository_id=repository.id, status="queued", stage="queued", message="Waiting to start")
    db.add(job)
    db.commit()
    db.refresh(job)
    _submit(job.id, repository.id, "sample", sample_name, None)
    return repository, job


def cancel_job(job_id: int) -> None:
    with _lock:
        event = _cancel.get(job_id)
        if event:
            event.set()


def _running(db: Session, repository_id: int) -> bool:
    job = db.scalar(
        select(AnalysisJob).where(
            AnalysisJob.repository_id == repository_id,
            AnalysisJob.status.in_(("queued", "running")),
        )
    )
    return job is not None


def _sample_path(sample_name: str) -> Path:
    if not sample_name.replace("_", "").isalnum():
        raise ValidationError("Unknown sample repository.")
    root = get_settings().samples_dir.resolve()
    candidate = (root / sample_name).resolve()
    if root not in candidate.parents or not candidate.is_dir():
        raise ValidationError("Unknown sample repository.")
    return candidate


def _submit(job_id: int, repository_id: int, kind: str, target: str, branch: str | None) -> None:
    event = threading.Event()
    with _lock:
        _cancel[job_id] = event
    _executor.submit(_run, job_id, repository_id, kind, target, branch, event)


def _run(job_id: int, repository_id: int, kind: str, target: str, branch: str | None, event: threading.Event) -> None:
    db = get_session_factory()()
    started = datetime.now(timezone.utc)
    try:
        repository = db.get(Repository, repository_id)
        job = db.get(AnalysisJob, job_id)
        if repository is None or job is None:
            return
        job.status = "running"
        job.stage = "preparing"
        job.progress = 5
        job.message = "Preparing workspace"
        db.commit()

        settings = get_settings()
        deadline = time.monotonic() + max(settings.repolense_analysis_timeout, 10)

        def cancel_check() -> None:
            if event.is_set():
                raise AnalysisCancelled("Analysis cancelled.")
            if time.monotonic() > deadline:
                raise AnalysisError("Analysis exceeded the configured time limit.")

        def progress(stage: str, percent: int, message: str) -> None:
            cancel_check()
            current = db.get(AnalysisJob, job_id)
            if current is None:
                return
            current.status = "running"
            current.stage = stage
            current.progress = percent
            current.message = message[:300]
            db.commit()
        if kind == "github":
            progress("cloning", 15, "Cloning repository")
            destination = Path(repository.local_path)
            meta = prepare_github(target, branch, destination, settings)
            root = destination
            metadata = {
                "name": meta["repo"],
                "url": meta["url"],
                "branch": meta["branch"],
                "commit_hash": meta["commit_hash"],
                "source_kind": "github",
            }
        else:
            root = _sample_path(target)
            metadata = {
                "name": target,
                "url": f"sample://{target}",
                "branch": "local",
                "commit_hash": "local-sample",
                "source_kind": "sample",
            }
        result = analyze_tree(root, metadata, settings, progress, cancel_check)
        finished = datetime.now(timezone.utc)
        result["metadata"]["duration_seconds"] = round((finished - started).total_seconds(), 3)
        result["metadata"]["analyzed_at"] = finished.isoformat()
        snapshot = Snapshot(
            repository_id=repository.id,
            job_id=job.id,
            commit_hash=result["metadata"].get("commit_hash") or "",
            summary_json=json.dumps(_summary(result)),
            result_json=json.dumps(result),
        )
        db.add(snapshot)
        db.flush()
        repository.latest_snapshot_id = snapshot.id
        repository.name = result["metadata"].get("name") or repository.name
        repository.description = result["metadata"].get("description") or ""
        repository.commit_hash = result["metadata"].get("commit_hash") or ""
        repository.branch = result["metadata"].get("branch") or repository.branch
        repository.status = "ready"
        repository.updated_at = finished
        job.status = "succeeded"
        job.stage = "done"
        job.progress = 100
        job.message = "Analysis complete"
        job.finished_at = finished
        db.commit()
        index_repository(repository.id, result, root)
    except AnalysisCancelled:
        _finish_error(db, job_id, repository_id, "cancelled", "Analysis cancelled.")
    except (AnalysisError, ValidationError) as exc:
        _finish_error(db, job_id, repository_id, "failed", str(exc))
    except Exception as exc:
        _finish_error(db, job_id, repository_id, "failed", f"Analysis failed: {exc.__class__.__name__}")
    finally:
        with _lock:
            _cancel.pop(job_id, None)
        db.close()


def _finish_error(db: Session, job_id: int, repository_id: int, status: str, message: str) -> None:
    job = db.get(AnalysisJob, job_id)
    repository = db.get(Repository, repository_id)
    if job:
        job.status = status
        job.error = message[:500]
        job.message = message[:300]
        job.finished_at = datetime.now(timezone.utc)
    if repository and status == "failed":
        repository.status = "failed"
    db.commit()


def _summary(result: dict) -> dict:
    meta = result.get("metadata") or {}
    return {
        "name": meta.get("name"),
        "description": meta.get("description"),
        "commit_hash": meta.get("commit_hash"),
        "branch": meta.get("branch"),
        "languages": result.get("languages") or [],
        "stats": result.get("stats") or {},
        "classification": (result.get("architecture") or {}).get("classification"),
        "duration_seconds": meta.get("duration_seconds"),
    }
