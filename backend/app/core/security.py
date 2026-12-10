"""URL validation, path confinement, and secret masking."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
_OWNER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")

_SECRET_ASSIGN = re.compile(
    r"(?i)\b([A-Za-z0-9_]*(?:api[_-]?key|api[_-]?secret|secret|password|passwd|pwd|token|credential|private[_-]?key)[A-Za-z0-9_]*)"
    r"(\s*[=:]\s*)([\'\"])([^\'\"]{8,})(\3)"
)
_AWS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-_\.=]{16,}")
_URL_CREDS = re.compile(r"(://)([^/\s:@]+):([^/\s@]+)@")


class ValidationError(ValueError):
    pass


def validate_github_url(url: str, branch: str | None = None) -> dict:
    """Accept only public https://github.com/owner/repo URLs."""
    raw = (url or "").strip()
    if not raw or any(ch.isspace() for ch in raw):
        raise ValidationError("Enter an https://github.com/owner/repo URL.")
    parsed = urlparse(raw)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
        raise ValidationError("Only public https://github.com repository URLs are accepted.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValidationError("Repository URLs cannot contain credentials, queries, or fragments.")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        raise ValidationError("The URL must include both a GitHub owner and repository name.")
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[: -len(".git")]
    if not _OWNER_RE.match(owner) or not _OWNER_RE.match(repo) or repo in {".", ".."}:
        raise ValidationError("The GitHub owner or repository name is not valid.")
    detected_branch = None
    if len(parts) > 2:
        if len(parts) == 4 and parts[2] == "tree":
            detected_branch = parts[3]
        else:
            raise ValidationError("Use https://github.com/owner/repo or a /tree/<branch> URL without extra path segments.")
    chosen = (branch or "").strip() or detected_branch
    if chosen:
        if (
            not _BRANCH_RE.match(chosen)
            or chosen.startswith("-")
            or chosen.startswith("/")
            or ".." in chosen.split("/")
            or "//" in chosen
        ):
            raise ValidationError("The branch name contains unsupported characters.")
    clone_url = f"https://github.com/{owner}/{repo}.git"
    return {"owner": owner, "repo": repo, "clone_url": clone_url, "branch": chosen, "url": f"https://github.com/{owner}/{repo}"}


def safe_repo_path(root: Path, relative: str) -> Path:
    """Resolve a relative workspace path and reject traversal, absolute paths, and symlink escapes."""
    if relative is None:
        raise ValidationError("A file path is required.")
    text = str(relative).strip().replace("\\", "/")
    if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise ValidationError("File paths must be relative to the repository workspace.")
    if "\x00" in text:
        raise ValidationError("The file path is not valid.")
    parts = PurePosixPath(text).parts
    if any(part in {"", ".", ".."} for part in parts):
        raise ValidationError("The file path is not valid.")
    root_resolved = root.resolve()
    candidate = root_resolved.joinpath(*parts)
    if candidate.is_symlink():
        raise ValidationError("Symbolic links are not opened.")
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:
        raise ValidationError("The file path is not valid.") from exc
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise ValidationError("The file path escapes the repository workspace.")
    return resolved


def mask_secrets(text: str) -> str:
    if not text:
        return text

    def _assign(match: re.Match) -> str:
        return f"{match.group(1)}{match.group(2)}{match.group(3)}[REDACTED]{match.group(5)}"

    masked = _SECRET_ASSIGN.sub(_assign, text)
    masked = _PRIVATE_KEY.sub("[REDACTED PRIVATE KEY]", masked)
    masked = _AWS_KEY.sub("[REDACTED]", masked)
    masked = _BEARER.sub("Bearer [REDACTED]", masked)
    masked = _URL_CREDS.sub(r"\1[REDACTED]@", masked)
    return masked


def posix_rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()
