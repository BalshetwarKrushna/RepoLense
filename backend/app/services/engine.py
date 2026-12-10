"""Clone, scan, and analyze a local tree. Repository code is never executed."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

from git import Repo

from app.config import Settings, get_settings
from app.core.security import validate_github_url
from app.parsers.registry import parse_file
from app.parsers.scanner import scan_tree
from app.services.assemble import assemble
from app.utils.parsing import file_hash


class AnalysisError(Exception):
    pass


class AnalysisCancelled(Exception):
    pass


def analyze_tree(root: Path, metadata: dict, settings: Settings | None = None, progress=None, cancel_check=None) -> dict:
    settings = settings or get_settings()
    _notify(progress, "scanning", 30, "Scanning files")
    scanned, skipped = scan_tree(root, settings, cancel_check)
    parsed = []
    total = max(len(scanned), 1)
    for index, item in enumerate(scanned):
        if cancel_check:
            cancel_check()
        _notify(progress, "parsing", 35 + int(30 * index / total), f"Parsing {item['path']}")
        parsed_item = parse_file(item["path"], item["language"], item["text"])
        parsed_item["hash"] = file_hash(item["text"])
        parsed_item["text"] = item["text"]
        parsed.append(parsed_item)
    _notify(progress, "analyzing", 75, "Recovering architecture, APIs, and dependencies")
    result = assemble(scanned, parsed, skipped, metadata)
    for item in parsed:
        item.pop("text", None)
    return result


def prepare_github(url: str, branch: str | None, destination: Path, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    spec = validate_github_url(url, branch)
    if destination.exists():
        _remove_tree(destination)
    destination.mkdir(parents=True, exist_ok=True)
    if not shutil.which("git"):
        raise AnalysisError("Git is not available on PATH. Install Git and try again.")
    hooks = destination.parent / ".hooks-empty"
    hooks.mkdir(parents=True, exist_ok=True)
    command = [
        "git",
        "-c", "protocol.file.allow=never",
        "-c", "protocol.ext.allow=never",
        "-c", f"core.hooksPath={hooks}",
        "-c", "core.fsmonitor=",
        "clone",
        "--depth", "1",
        "--single-branch",
        "--no-recurse-submodules",
    ]
    if spec["branch"]:
        command.extend(["--branch", spec["branch"]])
    command.extend([spec["clone_url"], str(destination)])
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "Never"
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=settings.repolense_clone_timeout,
            shell=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        _remove_tree(destination)
        raise AnalysisError("Cloning timed out.") from exc
    if completed.returncode != 0:
        _remove_tree(destination)
        detail = (completed.stderr or completed.stdout or "git clone failed").strip().splitlines()
        raise AnalysisError(detail[-1][:300] if detail else "git clone failed")
    size = _tree_size(destination)
    if size > settings.repolense_max_clone_bytes:
        _remove_tree(destination)
        raise AnalysisError("The clone exceeds the configured repository size limit.")
    try:
        repo = Repo(destination)
        commit = repo.head.commit.hexsha
        active_branch = spec["branch"] or (repo.active_branch.name if not repo.head.is_detached else "")
    except Exception as exc:
        _remove_tree(destination)
        raise AnalysisError("The clone completed but its commit could not be read.") from exc
    return {**spec, "commit_hash": commit, "branch": active_branch or spec["branch"] or ""}


def _tree_size(root: Path) -> int:
    total = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [name for name in dirnames if name != ".git"]
        for filename in filenames:
            try:
                total += (Path(dirpath) / filename).stat().st_size
            except OSError:
                continue
    return total


def _remove_tree(path: Path) -> None:
    def _on_error(func, target, _exc):
        os.chmod(target, stat.S_IWRITE)
        func(target)

    if path.exists():
        shutil.rmtree(path, onerror=_on_error)


def _notify(progress, stage: str, percent: int, message: str) -> None:
    if progress:
        progress(stage, percent, message)
