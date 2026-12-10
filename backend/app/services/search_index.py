"""FTS5 index over masked source. Keyword search is the fallback."""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import text

from app.core.security import mask_secrets, safe_repo_path
from app.database import get_engine


def index_repository(repository_id: int, result: dict, root: Path) -> None:
    engine = get_engine()
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM code_fts WHERE repo_id = :repo_id"), {"repo_id": str(repository_id)})
        allowed = {item["path"] for item in result.get("files") or []}
        for relative in sorted(allowed):
            try:
                target = safe_repo_path(root, relative)
            except Exception:
                continue
            if not target.is_file():
                continue
            try:
                content = mask_secrets(target.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if len(content) > 200_000:
                content = content[:200_000]
            connection.execute(
                text("INSERT INTO code_fts(repo_id, path, content) VALUES (:repo_id, :path, :content)"),
                {"repo_id": str(repository_id), "path": relative, "content": content},
            )


def search_repository(repository_id: int, query: str, limit: int = 20) -> list[dict]:
    tokens = re.findall(r"[A-Za-z0-9_]+", query or "")[:8]
    if not tokens:
        return []
    engine = get_engine()
    match = " AND ".join(f'"{token}"' for token in tokens)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT path, content FROM code_fts
                    WHERE repo_id = :repo_id AND code_fts MATCH :match
                    LIMIT :limit
                    """
                ),
                {"repo_id": str(repository_id), "match": match, "limit": limit},
            ).fetchall()
        return [_hit(row.path, row.content, tokens) for row in rows]
    except Exception:
        like = f"%{tokens[0]}%"
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT path, content FROM code_fts
                    WHERE repo_id = :repo_id AND content LIKE :like
                    LIMIT :limit
                    """
                ),
                {"repo_id": str(repository_id), "like": like, "limit": limit},
            ).fetchall()
        return [_hit(row.path, row.content, tokens) for row in rows]


def _hit(path: str, content: str, tokens: list[str]) -> dict:
    lines = content.splitlines()
    line_no = 1
    excerpt = lines[0][:180] if lines else ""
    lowered = [token.lower() for token in tokens]
    for index, line in enumerate(lines, start=1):
        if any(token in line.lower() for token in lowered):
            line_no = index
            excerpt = line.strip()[:180]
            break
    return {"type": "text", "path": path, "line": line_no, "excerpt": excerpt, "evidence_status": "verified"}
