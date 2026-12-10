"""Documentation export built from structured analysis results."""

from __future__ import annotations


def document_payload(result: dict) -> dict:
    meta = result.get("metadata") or {}
    return {
        "project": {
            "name": meta.get("name"),
            "description": meta.get("description"),
            "url": meta.get("url"),
            "branch": meta.get("branch"),
            "commit_hash": meta.get("commit_hash"),
        },
        "technology_stack": {
            "languages": result.get("languages") or [],
            "frameworks": result.get("frameworks") or [],
        },
        "architecture": {
            "classification": (result.get("architecture") or {}).get("classification"),
            "classification_status": (result.get("architecture") or {}).get("classification_status"),
            "summary": (result.get("architecture") or {}).get("summary"),
            "components": [
                {"label": node.get("label"), "files": node.get("files"), "evidence_status": node.get("evidence_status")}
                for node in (result.get("architecture") or {}).get("nodes") or []
            ],
        },
        "modules": [
            {"path": item.get("path"), "role": item.get("role"), "language": item.get("language")}
            for item in result.get("files") or []
            if item.get("role") not in {"module", "test"}
        ],
        "api": [
            {
                "method": item.get("method"), "path": item.get("path"), "handler": item.get("handler"),
                "file": item.get("file"), "start_line": item.get("start_line"),
                "prefix_status": item.get("prefix_status"), "evidence_status": item.get("evidence_status"),
            }
            for item in result.get("endpoints") or []
        ],
        "database": result.get("database") or {},
        "flows": [
            {"title": item.get("title"), "note": item.get("note"), "steps": item.get("steps")}
            for item in result.get("flows") or []
        ],
        "dependencies": {
            "external": result.get("dependencies", {}).get("external") or [],
            "cycles": result.get("dependencies", {}).get("cycles") or [],
        },
        "setup": result.get("setup") or {},
        "quality_findings": result.get("quality") or [],
        "limitations": result.get("limitations") or [],
        "stats": result.get("stats") or {},
    }


def render_markdown(result: dict) -> str:
    doc = document_payload(result)
    project = doc["project"]
    lines = [
        f"# {project.get('name') or 'Repository'}",
        "",
        project.get("description") or "No project description was found in a README or manifest.",
        "",
        f"- URL: {project.get('url') or 'local'}",
        f"- Branch: {project.get('branch') or 'unknown'}",
        f"- Commit: {project.get('commit_hash') or 'unknown'}",
        "",
        "## Technology stack",
        "",
    ]
    for language in doc["technology_stack"]["languages"]:
        lines.append(f"- {language['language']}: {language['files']} file(s), {language['lines']} non-blank line(s)")
    for framework in doc["technology_stack"]["frameworks"]:
        lines.append(f"- {framework['name']} ({framework['evidence_status']}, {framework['extraction_method']})")
    arch = doc["architecture"]
    lines.extend(["", "## Architecture", "", arch.get("summary") or "No architecture components were detected.", ""])
    lines.append("```mermaid")
    lines.append("flowchart LR")
    for component in arch["components"]:
        node = _id(component["label"])
        lines.append(f"    {node}[\"{_escape(component['label'])}\"]")
    lines.append("```")
    lines.extend(["", "## API", ""])
    if not doc["api"]:
        lines.append("No REST endpoints were extracted.")
    for endpoint in doc["api"]:
        lines.append(
            f"- `{endpoint['method']} {endpoint['path']}` in `{endpoint['file']}:{endpoint['start_line']}` "
            f"({endpoint['evidence_status']}, prefix {endpoint['prefix_status']})"
        )
    lines.extend(["", "## Database", ""])
    entities = (doc["database"] or {}).get("entities") or []
    if not entities:
        lines.append("No database schema was extracted.")
    for entity in entities:
        lines.append(f"### {entity['name']} ({entity.get('technology')})")
        lines.append("")
        for field in entity.get("fields") or []:
            flags = []
            if field.get("primary_key"):
                flags.append("primary key")
            if field.get("foreign_key"):
                flags.append(f"fk {field['foreign_key']}")
            if field.get("required"):
                flags.append("required")
            suffix = f" ({', '.join(flags)})" if flags else ""
            lines.append(f"- `{field['name']}` {field.get('data_type') or 'unknown'}{suffix}")
        lines.append("")
    lines.extend(["## Setup", ""])
    setup = doc["setup"]
    for command in (setup.get("install_commands") or []) + (setup.get("start_commands") or []):
        lines.append(f"- `{command['command']}` ({command['status']})")
    if not setup.get("install_commands") and not setup.get("start_commands"):
        lines.append("No setup commands were extracted.")
    lines.extend(["", "RepoLense does not execute these commands.", "", "## Limitations", ""])
    for item in doc["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def _id(label: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in label)
    return cleaned or "Node"


def _escape(label: str) -> str:
    return label.replace('"', "'")
