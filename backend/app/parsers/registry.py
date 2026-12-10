"""Parser registry."""

from __future__ import annotations

from app.parsers.config_lang import parse_config
from app.parsers.java_lang import parse_java
from app.parsers.javascript_lang import parse_javascript
from app.parsers.python_lang import parse_python
from app.parsers.sql_lang import parse_prisma, parse_sql

_BY_LANGUAGE = {
    "python": parse_python,
    "javascript": parse_javascript,
    "typescript": parse_javascript,
    "sql": parse_sql,
    "prisma": parse_prisma,
    "java": parse_java,
    "json": parse_config,
    "yaml": parse_config,
    "toml": parse_config,
    "markdown": parse_config,
    "dotenv": parse_config,
}


def parse_file(path: str, language: str, source: str) -> dict:
    parser = _BY_LANGUAGE.get(language)
    if parser is None:
        return {
            "path": path,
            "language": language,
            "semantic": False,
            "parse_error": None,
            "lines": source.count("\n") + 1,
            "nonblank": len([line for line in source.splitlines() if line.strip()]),
            "docstring": "",
            "imports": [],
            "symbols": [],
            "routers": [],
            "apps": [],
            "endpoints": [],
            "includes": [],
            "entities": [],
            "schemas": [],
            "hints": [],
            "env_vars": [],
            "frontend_calls": [],
            "extraction_method": "file_detection",
            "note": f"Basic file detection only. RepoLense does not perform semantic analysis for {language}.",
        }
    try:
        parsed = parser(path, source)
    except Exception as exc:  # malformed input must not abort the repository
        parsed = parser.__wrapped__ if False else {
            "path": path,
            "language": language,
            "semantic": False,
            "parse_error": f"Parser error: {exc.__class__.__name__}",
            "lines": source.count("\n") + 1,
            "nonblank": 0,
            "imports": [],
            "symbols": [],
            "routers": [],
            "apps": [],
            "endpoints": [],
            "includes": [],
            "entities": [],
            "schemas": [],
            "hints": [],
            "env_vars": [],
            "frontend_calls": [],
            "extraction_method": "parser_error",
        }
    parsed["path"] = path
    for entity in parsed.get("entities") or []:
        entity["file"] = path
    return parsed
