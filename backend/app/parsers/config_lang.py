"""Manifest, README, YAML, and environment example parsing."""

from __future__ import annotations

import json
import re

import yaml


def parse_config(path: str, source: str) -> dict:
    language = _language(path)
    data = {
        "path": path, "language": language, "semantic": language in {"json", "yaml", "toml", "markdown", "dotenv"},
        "parse_error": None, "lines": source.count("\n") + 1,
        "nonblank": len([line for line in source.splitlines() if line.strip()]),
        "docstring": "", "imports": [], "symbols": [], "routers": [], "apps": [],
        "endpoints": [], "includes": [], "entities": [], "schemas": [], "hints": [],
        "env_vars": [], "frontend_calls": [], "manifest": None, "readme": None,
        "extraction_method": "config_parse",
    }
    name = path.rsplit("/", 1)[-1].lower()
    try:
        if name == "package.json":
            data["manifest"] = _package_json(source)
            data["hints"].append("node")
        elif name == "requirements.txt":
            data["manifest"] = _requirements(source)
        elif name == "pyproject.toml":
            data["manifest"] = _pyproject(source)
        elif name in {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}:
            data["manifest"] = _compose(source)
        elif language == "yaml":
            yaml.safe_load(source)
        elif language == "json":
            json.loads(source)
        elif language == "markdown":
            data["readme"] = _readme(source) if name.startswith("readme") else {"text": source[:20000]}
        elif language == "dotenv" or name.endswith(".env.example"):
            data["env_vars"] = _dotenv(source)
    except (json.JSONDecodeError, yaml.YAMLError, ValueError) as exc:
        data["parse_error"] = f"Could not parse {name}: {exc.__class__.__name__}"
    return data


def _language(path: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    if name.endswith((".yml", ".yaml")):
        return "yaml"
    if name.endswith(".json"):
        return "json"
    if name.endswith(".toml"):
        return "toml"
    if name.endswith(".md"):
        return "markdown"
    if "env" in name:
        return "dotenv"
    return "text"


def _package_json(source: str) -> dict:
    parsed = json.loads(source)
    return {
        "kind": "package.json",
        "name": parsed.get("name"),
        "description": parsed.get("description"),
        "scripts": parsed.get("scripts") or {},
        "dependencies": sorted((parsed.get("dependencies") or {}).keys()),
        "dev_dependencies": sorted((parsed.get("devDependencies") or {}).keys()),
        "engines": parsed.get("engines") or {},
        "main": parsed.get("main"),
    }


def _requirements(source: str) -> dict:
    packages = []
    for line in source.splitlines():
        text = line.split("#", 1)[0].strip()
        if not text or text.startswith("-"):
            continue
        name = re.split(r"[<>=!~\[]", text, maxsplit=1)[0].strip()
        if name:
            packages.append(name)
    return {"kind": "requirements.txt", "dependencies": packages}


def _pyproject(source: str) -> dict:
    import tomllib
    parsed = tomllib.loads(source)
    project = parsed.get("project") or {}
    deps = project.get("dependencies") or []
    names = []
    for dep in deps:
        names.append(re.split(r"[<>=!~\[]", str(dep), maxsplit=1)[0].strip())
    return {
        "kind": "pyproject.toml",
        "name": project.get("name"),
        "description": project.get("description"),
        "requires_python": project.get("requires-python"),
        "dependencies": [name for name in names if name],
        "scripts": (project.get("scripts") or {}),
    }


def _compose(source: str) -> dict:
    parsed = yaml.safe_load(source) or {}
    services = []
    for name, body in (parsed.get("services") or {}).items():
        if not isinstance(body, dict):
            continue
        image = str(body.get("image") or "")
        services.append({"name": name, "image": image, "has_build": "build" in body})
    return {"kind": "compose", "services": services}


def _dotenv(source: str) -> list[dict]:
    found = []
    for index, line in enumerate(source.splitlines(), start=1):
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        name = text.split("=", 1)[0].strip()
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
            found.append({"name": name, "line": index, "status": "verified", "source": "env_example"})
    return found


def _readme(source: str) -> dict:
    endpoints = []
    for match in re.finditer(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[A-Za-z0-9_./{}\-]+)", source):
        endpoints.append({"method": match.group(1).upper(), "path": match.group(2).rstrip(".,)")})
    technologies = []
    catalog = [
        "FastAPI", "Flask", "Django", "React", "Express", "Mongoose", "SQLAlchemy",
        "Prisma", "PostgreSQL", "MySQL", "MongoDB", "SQLite", "Spring", "Vue", "Angular",
        "Rails", "Next.js",
    ]
    lower = source.lower()
    for name in catalog:
        if name.lower() in lower:
            technologies.append(name)
    commands = re.findall(r"(?m)^(?:\$ |npm |pnpm |yarn |pip |pip3 |python |python3 |uvicorn |flask |node |mvn |gradle )\S.*$", source)
    fenced = re.findall(r"```(?:bash|sh|shell|console)?\n(.*?)```", source, re.S)
    for block in fenced:
        for line in block.splitlines():
            text = line.strip().lstrip("$").strip()
            if text and text not in commands:
                commands.append(text)
    referenced = re.findall(r"`([A-Za-z0-9_./\-]+\.[A-Za-z0-9]+)`", source)
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", source) if part.strip() and not part.strip().startswith("#")]
    return {
        "text": source[:20000],
        "summary": (paragraphs[0] if paragraphs else "").split("\n")[0][:400],
        "endpoints": endpoints,
        "technologies": technologies,
        "commands": commands[:20],
        "referenced_files": referenced[:40],
    }
