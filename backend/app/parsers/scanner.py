"""File scanning with exclusion rules and resource limits."""

from __future__ import annotations

import os
from pathlib import Path

from app.config import Settings

SKIP_DIRS = {
    ".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build",
    ".next", "coverage", ".pytest_cache", ".mypy_cache", "vendor", "target",
    ".idea", ".vscode", "site-packages", ".tox", "htmlcov",
}
CODE_EXTENSIONS = {
    ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".sql", ".java",
    ".go", ".rb", ".php", ".prisma", ".css", ".scss", ".html", ".rs", ".cs",
}
TEXT_EXTENSIONS = CODE_EXTENSIONS | {
    ".json", ".yml", ".yaml", ".md", ".txt", ".toml", ".ini", ".cfg", ".xml",
    ".properties", ".gradle", ".env",
}
LANGUAGE_BY_EXT = {
    ".py": "python", ".pyi": "python", ".js": "javascript", ".mjs": "javascript",
    ".cjs": "javascript", ".jsx": "javascript", ".ts": "typescript", ".tsx": "typescript",
    ".sql": "sql", ".json": "json", ".yml": "yaml", ".yaml": "yaml", ".md": "markdown",
    ".toml": "toml", ".java": "java", ".go": "go", ".rb": "ruby", ".php": "php",
    ".prisma": "prisma", ".html": "html", ".css": "css", ".scss": "scss", ".rs": "rust",
    ".cs": "csharp", ".xml": "xml", ".txt": "text", ".ini": "ini", ".cfg": "ini",
    ".properties": "properties", ".gradle": "groovy",
}
SENSITIVE_NAMES = {".env", ".env.local", ".env.production", ".env.development", "id_rsa", "credentials.json", "secrets.json"}
ALLOWED_ENV_NAMES = {".env.example", ".env.sample", ".env.template"}
MINIFIED_SUFFIXES = (".min.js", ".min.css", ".bundle.js")
SEMANTIC_LANGUAGES = {"python", "javascript", "typescript", "sql", "json", "yaml", "toml", "prisma", "java", "markdown"}


class ScanLimit(Exception):
    pass


def language_for(path: str) -> str:
    name = Path(path).name.lower()
    if name in ALLOWED_ENV_NAMES or name.endswith(".env.example"):
        return "dotenv"
    return LANGUAGE_BY_EXT.get(Path(path).suffix.lower(), "other")


def _is_sensitive(name: str) -> bool:
    lower = name.lower()
    if lower in ALLOWED_ENV_NAMES or lower.endswith(".env.example"):
        return False
    if lower in SENSITIVE_NAMES or lower.endswith(".pem") or lower.endswith(".key"):
        return True
    return lower.startswith(".env")


def _is_minified(name: str, size: int) -> bool:
    lower = name.lower()
    return lower.endswith(MINIFIED_SUFFIXES) or (lower.endswith(".js") and size > 50_000 and ".min." in lower)


def scan_tree(root: Path, settings: Settings, cancel_check=None) -> tuple[list[dict], list[dict]]:
    files: list[dict] = []
    skipped: list[dict] = []
    total = 0
    root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if cancel_check:
            cancel_check()
        current = Path(dirpath)
        kept: list[str] = []
        for dirname in list(dirnames):
            full = current / dirname
            if dirname in SKIP_DIRS or dirname.startswith(".") or full.is_symlink():
                reason = "symlink" if full.is_symlink() else "excluded_directory"
                skipped.append({"path": full.relative_to(root).as_posix(), "reason": reason})
            else:
                kept.append(dirname)
        dirnames[:] = kept
        for filename in filenames:
            if cancel_check:
                cancel_check()
            full = current / filename
            relative = full.relative_to(root).as_posix()
            if full.is_symlink():
                skipped.append({"path": relative, "reason": "symlink"})
                continue
            if _is_sensitive(filename):
                skipped.append({"path": relative, "reason": "sensitive_file"})
                continue
            suffix = full.suffix.lower()
            if filename not in ALLOWED_ENV_NAMES and suffix not in TEXT_EXTENSIONS and filename not in {"Dockerfile", "Makefile"}:
                skipped.append({"path": relative, "reason": "unsupported_or_binary"})
                continue
            try:
                size = full.stat().st_size
            except OSError:
                skipped.append({"path": relative, "reason": "unreadable"})
                continue
            if _is_minified(filename, size):
                skipped.append({"path": relative, "reason": "minified"})
                continue
            if size > settings.repolense_max_file_bytes:
                skipped.append({"path": relative, "reason": "file_too_large"})
                continue
            if len(files) >= settings.repolense_max_files:
                skipped.append({"path": relative, "reason": "file_count_limit"})
                continue
            if total + size > settings.repolense_max_total_bytes:
                skipped.append({"path": relative, "reason": "repository_size_limit"})
                continue
            try:
                blob = full.read_bytes()
            except OSError:
                skipped.append({"path": relative, "reason": "unreadable"})
                continue
            if b"\x00" in blob[:1024]:
                skipped.append({"path": relative, "reason": "binary"})
                continue
            text = blob.decode("utf-8", errors="replace")
            total += size
            language = language_for(relative)
            files.append({
                "path": relative,
                "language": language,
                "size": size,
                "text": text,
                "semantic": language in SEMANTIC_LANGUAGES or language == "dotenv",
            })
    files.sort(key=lambda item: item["path"])
    return files, skipped
