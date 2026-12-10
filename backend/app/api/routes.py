"""HTTP API."""

from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.security import ValidationError, mask_secrets, safe_repo_path
from app.database import get_db
from app.models import AnalysisJob, ChatMessage, OnboardingProgress, Repository, Snapshot
from app.services.assistant import answer_question
from app.services.docs_export import document_payload, render_markdown
from app.services.impact import analyze_impact, compare_results
from app.services.jobs import cancel_job, start_github_analysis, start_sample_analysis
from app.services.search_index import search_repository

router = APIRouter(prefix="/api")


class AnalyzeRequest(BaseModel):
    url: str = Field(min_length=12, max_length=300)
    branch: str | None = None


class ImpactRequest(BaseModel):
    file: str
    symbol: str | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    send_source: bool = False


class OnboardingUpdate(BaseModel):
    step_id: str = Field(min_length=1, max_length=120)
    completed: bool


def _error(status: int, detail: str) -> None:
    raise HTTPException(status_code=status, detail=detail)


def _repo(db: Session, repository_id: int) -> Repository:
    repository = db.get(Repository, repository_id)
    if repository is None:
        _error(404, "Repository not found.")
    return repository


def _result(db: Session, repository_id: int) -> tuple[Repository, dict, Snapshot]:
    repository = _repo(db, repository_id)
    if not repository.latest_snapshot_id:
        _error(404, "This repository has no completed analysis.")
    snapshot = db.get(Snapshot, repository.latest_snapshot_id)
    if snapshot is None:
        _error(404, "This repository has no completed analysis.")
    return repository, json.loads(snapshot.result_json), snapshot


def _workspace(repository: Repository) -> Path:
    return Path(repository.local_path)


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    return {"status": "ok", "ai_configured": settings.ai_configured, "gemini_model": settings.gemini_model}


@router.get("/config")
def config() -> dict:
    settings = get_settings()
    return {
        "ai_configured": settings.ai_configured,
        "limits": {
            "max_files": settings.repolense_max_files,
            "max_file_bytes": settings.repolense_max_file_bytes,
            "max_total_bytes": settings.repolense_max_total_bytes,
            "max_clone_bytes": settings.repolense_max_clone_bytes,
            "clone_timeout": settings.repolense_clone_timeout,
            "analysis_timeout": settings.repolense_analysis_timeout,
        },
    }


@router.get("/samples")
def samples() -> dict:
    root = get_settings().samples_dir
    names = sorted(path.name for path in root.iterdir() if path.is_dir()) if root.exists() else []
    return {"samples": names}


@router.post("/repositories/analyze", status_code=202)
def analyze(body: AnalyzeRequest, db: Session = Depends(get_db)) -> dict:
    try:
        repository, job = start_github_analysis(db, body.url, body.branch)
    except ValidationError as exc:
        _error(400, str(exc))
    return {"repository_id": repository.id, "job_id": job.id}


@router.post("/samples/{sample_name}/analyze", status_code=202)
def analyze_sample(sample_name: str, db: Session = Depends(get_db)) -> dict:
    try:
        repository, job = start_sample_analysis(db, sample_name)
    except ValidationError as exc:
        _error(400, str(exc))
    return {"repository_id": repository.id, "job_id": job.id}


@router.get("/repositories")
def list_repositories(db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Repository).order_by(Repository.updated_at.desc())).all()
    return {"repositories": [_repo_summary(db, row) for row in rows]}


@router.get("/repositories/{repository_id}")
def get_repository(repository_id: int, db: Session = Depends(get_db)) -> dict:
    repository = _repo(db, repository_id)
    return _repo_summary(db, repository)


@router.delete("/repositories/{repository_id}", status_code=204)
def delete_repository(repository_id: int, db: Session = Depends(get_db)) -> Response:
    repository = _repo(db, repository_id)
    if repository.source_kind == "github":
        folder = Path(get_settings().workspace_dir) / str(repository.id)
        _remove_tree(folder)
    from sqlalchemy import text
    from app.database import get_engine
    with get_engine().begin() as connection:
        connection.execute(text("DELETE FROM code_fts WHERE repo_id = :repo_id"), {"repo_id": str(repository.id)})
    db.delete(repository)
    db.commit()
    return Response(status_code=204)


@router.post("/repositories/{repository_id}/reanalyze", status_code=202)
def reanalyze(repository_id: int, db: Session = Depends(get_db)) -> dict:
    repository = _repo(db, repository_id)
    try:
        if repository.source_kind == "sample":
            _, job = start_sample_analysis(db, repository.name)
        else:
            _, job = start_github_analysis(db, repository.url, repository.branch or None)
    except ValidationError as exc:
        _error(400, str(exc))
    return {"repository_id": repository.id, "job_id": job.id}


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db)) -> dict:
    job = db.get(AnalysisJob, job_id)
    if job is None:
        _error(404, "Job not found.")
    return _job_payload(job)


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: int, db: Session = Depends(get_db)) -> dict:
    job = db.get(AnalysisJob, job_id)
    if job is None:
        _error(404, "Job not found.")
    if job.status in {"succeeded", "failed", "cancelled"}:
        return _job_payload(job)
    cancel_job(job_id)
    return _job_payload(job)


@router.get("/repositories/{repository_id}/overview")
def overview(repository_id: int, db: Session = Depends(get_db)) -> dict:
    _repository, result, snapshot = _result(db, repository_id)
    return {
        "snapshot_id": snapshot.id,
        "metadata": result.get("metadata"),
        "stats": result.get("stats"),
        "languages": result.get("languages"),
        "frameworks": result.get("frameworks"),
        "entry_points": result.get("entry_points"),
        "findings": result.get("findings"),
        "skipped": result.get("skipped"),
        "architecture_summary": {
            "classification": result.get("architecture", {}).get("classification"),
            "classification_status": result.get("architecture", {}).get("classification_status"),
            "summary": result.get("architecture", {}).get("summary"),
            "patterns": result.get("architecture", {}).get("patterns"),
        },
        "coverage": result.get("coverage"),
        "limitations": result.get("limitations"),
        "module_stats": result.get("dependencies", {}).get("module_stats"),
    }


@router.get("/repositories/{repository_id}/architecture")
def architecture(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return _result(db, repository_id)[1].get("architecture") or {}


@router.get("/repositories/{repository_id}/endpoints")
def endpoints(repository_id: int, db: Session = Depends(get_db)) -> dict:
    result = _result(db, repository_id)[1]
    return {"endpoints": result.get("endpoints") or [], "openapi": result.get("openapi") or {}}


@router.get("/repositories/{repository_id}/database")
def database(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return _result(db, repository_id)[1].get("database") or {"entities": [], "relationships": [], "diagram": {"nodes": [], "edges": []}}


@router.get("/repositories/{repository_id}/dependencies")
def dependencies(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return _result(db, repository_id)[1].get("dependencies") or {}


@router.get("/repositories/{repository_id}/flows")
def flows(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return {"flows": _result(db, repository_id)[1].get("flows") or []}


@router.get("/repositories/{repository_id}/features")
def features(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return {"features": _result(db, repository_id)[1].get("features") or []}


@router.post("/repositories/{repository_id}/impact")
def impact(repository_id: int, body: ImpactRequest, db: Session = Depends(get_db)) -> dict:
    result = _result(db, repository_id)[1]
    report = analyze_impact(result, body.file, body.symbol)
    if report.get("error"):
        _error(404, report["error"])
    return report


@router.get("/repositories/{repository_id}/quality")
def quality(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return {"findings": _result(db, repository_id)[1].get("quality") or []}


@router.get("/repositories/{repository_id}/documentation-check")
def documentation_check(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return _result(db, repository_id)[1].get("documentation_check") or {"items": []}


@router.get("/repositories/{repository_id}/missing-connections")
def missing_connections(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return {"items": _result(db, repository_id)[1].get("missing_connections") or []}


@router.get("/repositories/{repository_id}/setup")
def setup(repository_id: int, db: Session = Depends(get_db)) -> dict:
    return _result(db, repository_id)[1].get("setup") or {}


@router.get("/repositories/{repository_id}/onboarding")
def onboarding(repository_id: int, db: Session = Depends(get_db)) -> dict:
    result = _result(db, repository_id)[1]
    done = {
        row.step_id: bool(row.completed)
        for row in db.scalars(select(OnboardingProgress).where(OnboardingProgress.repository_id == repository_id))
    }
    steps = []
    for step in result.get("onboarding") or []:
        steps.append({**step, "completed": done.get(step["id"], False)})
    return {"steps": steps}


@router.put("/repositories/{repository_id}/onboarding")
def update_onboarding(repository_id: int, body: OnboardingUpdate, db: Session = Depends(get_db)) -> dict:
    _repo(db, repository_id)
    row = db.scalar(
        select(OnboardingProgress).where(
            OnboardingProgress.repository_id == repository_id,
            OnboardingProgress.step_id == body.step_id,
        )
    )
    if row is None:
        row = OnboardingProgress(repository_id=repository_id, step_id=body.step_id, completed=int(body.completed))
        db.add(row)
    else:
        row.completed = int(body.completed)
    db.commit()
    return {"step_id": body.step_id, "completed": body.completed}


@router.get("/repositories/{repository_id}/snapshots")
def snapshots(repository_id: int, db: Session = Depends(get_db)) -> dict:
    _repo(db, repository_id)
    rows = db.scalars(select(Snapshot).where(Snapshot.repository_id == repository_id).order_by(Snapshot.id.asc())).all()
    return {
        "snapshots": [
            {"id": row.id, "commit_hash": row.commit_hash, "created_at": row.created_at.isoformat(), "summary": json.loads(row.summary_json or "{}")}
            for row in rows
        ]
    }


@router.get("/repositories/{repository_id}/compare")
def compare(
    repository_id: int,
    left: int = Query(...),
    right: int = Query(...),
    db: Session = Depends(get_db),
) -> dict:
    _repo(db, repository_id)
    left_row = db.get(Snapshot, left)
    right_row = db.get(Snapshot, right)
    if not left_row or not right_row or left_row.repository_id != repository_id or right_row.repository_id != repository_id:
        _error(404, "Snapshot not found for this repository.")
    return compare_results(json.loads(left_row.result_json), json.loads(right_row.result_json))


@router.get("/repositories/{repository_id}/files")
def files(repository_id: int, db: Session = Depends(get_db)) -> dict:
    result = _result(db, repository_id)[1]
    return {"files": result.get("files") or [], "tree": _tree(result.get("files") or [])}


@router.get("/repositories/{repository_id}/source")
def source(repository_id: int, path: str = Query(...), db: Session = Depends(get_db)) -> dict:
    repository, result, _snapshot = _result(db, repository_id)
    allowed = {item["path"]: item for item in result.get("files") or []}
    try:
        relative = path.replace("\\", "/")
        target = safe_repo_path(_workspace(repository), relative)
    except ValidationError as exc:
        _error(400, str(exc))
    record = allowed.get(relative)
    if record is None or not target.is_file():
        _error(404, "File is not part of the analyzed workspace.")
    if target.stat().st_size > get_settings().repolense_max_file_bytes:
        _error(413, "File exceeds the configured size limit.")
    content = mask_secrets(target.read_text(encoding="utf-8", errors="replace"))
    line_count = content.count("\n") + 1
    incoming = [edge["source"] for edge in result.get("dependencies", {}).get("internal_edges") or [] if edge["target"] == relative]
    outgoing = [edge["target"] for edge in result.get("dependencies", {}).get("internal_edges") or [] if edge["source"] == relative]
    return {
        "path": relative,
        "language": record.get("language"),
        "content": content,
        "line_count": line_count,
        "metadata": {"lines": record.get("lines"), "nonblank": record.get("nonblank"), "hash": record.get("hash"), "role": record.get("role"), "tags": record.get("tags")},
        "symbols": record.get("symbols") or [],
        "imports": record.get("imports") or [],
        "endpoints": [ep for ep in result.get("endpoints") or [] if ep.get("file") == relative],
        "entities": [entity for entity in result.get("database", {}).get("entities") or [] if entity.get("file") == relative],
        "incoming": incoming,
        "outgoing": outgoing,
    }


@router.get("/repositories/{repository_id}/search")
def search(repository_id: int, q: str = Query(..., min_length=1), limit: int = Query(20, ge=1, le=50), db: Session = Depends(get_db)) -> dict:
    result = _result(db, repository_id)[1]
    hits = search_repository(repository_id, q, limit)
    lowered = q.lower()
    for item in result.get("files") or []:
        for symbol in item.get("symbols") or []:
            if lowered in symbol["name"].lower():
                hits.append({"type": "symbol", "path": item["path"], "line": symbol.get("start_line") or 1, "excerpt": f"{symbol['kind']} {symbol['name']}", "evidence_status": "verified"})
    return {"hits": hits[:limit]}


@router.get("/repositories/{repository_id}/chat")
def chat_history(repository_id: int, db: Session = Depends(get_db)) -> dict:
    _repo(db, repository_id)
    rows = db.scalars(select(ChatMessage).where(ChatMessage.repository_id == repository_id).order_by(ChatMessage.id.asc())).all()
    return {"messages": [{"id": row.id, "role": row.role, "content": row.content, "mode": row.mode, "created_at": row.created_at.isoformat()} for row in rows]}


@router.post("/repositories/{repository_id}/chat")
def chat(repository_id: int, body: ChatRequest, db: Session = Depends(get_db)) -> dict:
    result = _result(db, repository_id)[1]
    reply = answer_question(repository_id, result, body.message, body.send_source)
    db.add(ChatMessage(repository_id=repository_id, role="user", content=body.message, mode=reply["mode"]))
    db.add(ChatMessage(repository_id=repository_id, role="assistant", content=reply["answer"], mode=reply["mode"]))
    db.commit()
    return reply


@router.get("/repositories/{repository_id}/documentation")
def documentation(repository_id: int, db: Session = Depends(get_db)) -> dict:
    result = _result(db, repository_id)[1]
    return {"markdown": render_markdown(result), "document": document_payload(result)}


@router.get("/repositories/{repository_id}/export")
def export(repository_id: int, format: str = Query("md"), db: Session = Depends(get_db)) -> Response:
    repository, result, _snapshot = _result(db, repository_id)
    if format in {"md", "markdown"}:
        content = render_markdown(result)
        media = "text/markdown"
        name = f"{repository.name}.md"
    elif format == "json":
        content = json.dumps(document_payload(result), indent=2)
        media = "application/json"
        name = f"{repository.name}.json"
    else:
        _error(400, "Format must be md or json.")
    return Response(content=content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _repo_summary(db: Session, repository: Repository) -> dict:
    summary = {}
    if repository.latest_snapshot_id:
        snapshot = db.get(Snapshot, repository.latest_snapshot_id)
        if snapshot:
            summary = json.loads(snapshot.summary_json or "{}")
    job = db.scalar(select(AnalysisJob).where(AnalysisJob.repository_id == repository.id).order_by(AnalysisJob.id.desc()))
    return {
        "id": repository.id,
        "name": repository.name,
        "owner": repository.owner,
        "url": repository.url,
        "branch": repository.branch,
        "commit_hash": repository.commit_hash,
        "description": repository.description,
        "status": repository.status,
        "source_kind": repository.source_kind,
        "latest_snapshot_id": repository.latest_snapshot_id,
        "summary": summary,
        "job": _job_payload(job) if job else None,
        "created_at": repository.created_at.isoformat() if repository.created_at else None,
        "updated_at": repository.updated_at.isoformat() if repository.updated_at else None,
    }


def _job_payload(job: AnalysisJob) -> dict:
    return {
        "id": job.id,
        "repository_id": job.repository_id,
        "status": job.status,
        "progress": job.progress,
        "stage": job.stage,
        "message": job.message,
        "error": job.error,
    }


def _tree(files: list[dict]) -> list[dict]:
    root: dict = {"children": {}}
    for item in files:
        cursor = root
        parts = item["path"].split("/")
        for part in parts[:-1]:
            cursor = cursor["children"].setdefault(part, {"children": {}})
        cursor["children"][parts[-1]] = {"file": item}
    def emit(name: str, node: dict) -> dict:
        if "file" in node:
            record = node["file"]
            return {"name": name, "path": record["path"], "type": "file", "language": record.get("language")}
        children = [emit(child, value) for child, value in sorted(node.get("children", {}).items())]
        return {"name": name, "type": "dir", "children": children}
    return [emit(name, node) for name, node in sorted(root["children"].items())]


def _remove_tree(path: Path) -> None:
    def _on_error(func, target, _exc):
        os.chmod(target, stat.S_IWRITE)
        func(target)
    if path.exists():
        shutil.rmtree(path, onerror=_on_error)
