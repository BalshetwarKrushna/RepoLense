"""Basic Java and Spring annotation extraction. This is not a full Java compiler."""

from __future__ import annotations

import re

from app.utils.parsing import line_of

MAPPING = {
    "GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT",
    "PatchMapping": "PATCH", "DeleteMapping": "DELETE",
}


def parse_java(path: str, source: str) -> dict:
    classes = []
    for match in re.finditer(r"\b(?:public\s+)?(?:class|interface|enum)\s+([A-Za-z_]\w*)", source):
        classes.append({
            "name": match.group(1), "kind": "class", "start_line": line_of(source, match.start()),
            "end_line": line_of(source, match.start()), "complexity": None, "calls": [], "params": [],
        })
    endpoints = []
    class_prefix = ""
    class_name = ""
    class_start = 1
    lines = source.splitlines()
    pending = []
    for index, line in enumerate(lines, start=1):
        request = re.search(r"@RequestMapping\(\s*\"([^\"]+)\"\s*\)", line)
        if request and "class " in " ".join(lines[index:index + 3]):
            class_prefix = request.group(1)
        mapping_name = re.search(r"@RequestMapping\(\s*\"([^\"]+)\"\s*\)", line)
        if "class " in line:
            class_match = re.search(r"class\s+([A-Za-z_]\w*)", line)
            class_name = class_match.group(1) if class_match else class_name
            class_start = index
            for note in pending:
                if note.startswith("prefix:"):
                    class_prefix = note.split(":", 1)[1]
            pending = []
        if mapping_name and "class " not in line:
            pending.append(f"prefix:{mapping_name.group(1)}")
        method_match = re.search(r"@(GetMapping|PostMapping|PutMapping|PatchMapping|DeleteMapping)(?:\(\s*\"([^\"]*)\"\s*\))?", line)
        if method_match:
            path = method_match.group(2) or ""
            signature = " ".join(lines[index - 1:index + 2])
            handler_match = re.search(r"\b([A-Za-z_]\w*)\s*\(", signature[signature.find(method_match.group(0)) + len(method_match.group(0)):])
            handler = handler_match.group(1) if handler_match else "handler"
            full = _join(class_prefix, path)
            path_params = [
                {"name": name, "annotation": None, "kind": "path", "evidence_status": "verified"}
                for name in re.findall(r"\{([A-Za-z_]\w*)\}", full)
            ]
            body = []
            for body_match in re.finditer(r"@RequestBody\s+([A-Za-z_]\w+)\s+([A-Za-z_]\w+)", signature):
                body.append({"name": body_match.group(2), "annotation": body_match.group(1), "kind": "body", "evidence_status": "verified"})
            endpoints.append({
                "router_name": class_name or "controller",
                "methods": [MAPPING[method_match.group(1)]],
                "method_status": "verified",
                "raw_path": path or "/",
                "path": full,
                "resolved_path": full,
                "prefix_status": "verified" if class_prefix else "inferred",
                "handler": handler,
                "start_line": index,
                "end_line": index,
                "params": path_params + body,
                "response_model": None,
                "status_code": None,
                "status_code_status": "unknown",
                "auth": [],
                "calls": [],
                "evidence_status": "verified",
                "extraction_method": "java_annotation_scan",
                "controller": class_name,
                "class_prefix": class_prefix,
            })
    entity = _jpa(source, path)
    return {
        "path": path, "language": "java", "semantic": True, "parse_error": None,
        "lines": source.count("\n") + 1,
        "nonblank": len([line for line in lines if line.strip()]),
        "docstring": "", "imports": [], "symbols": classes, "routers": [],
        "apps": [{"name": class_name, "line": class_start, "kind": "spring"}] if endpoints else [],
        "endpoints": endpoints, "includes": [], "entities": [entity] if entity else [],
        "schemas": [], "hints": ["spring"] if endpoints or "@SpringBootApplication" in source else (["jpa"] if entity else []),
        "env_vars": [], "frontend_calls": [], "extraction_method": "java_annotation_scan",
        "note": "Java support extracts annotations and declarations. Call graphs are not reconstructed.",
    }


def _join(prefix: str, path: str) -> str:
    parts = [part.strip("/") for part in (prefix, path) if part and part.strip("/")]
    return "/" + "/".join(parts) if parts else "/"


def _jpa(source: str, path: str) -> dict | None:
    if "@Entity" not in source:
        return None
    class_match = re.search(r"class\s+([A-Za-z_]\w*)", source)
    table = re.search(r'@Table\(\s*name\s*=\s*"([^"]+)"\s*\)', source)
    name = table.group(1) if table else (class_match.group(1).lower() if class_match else "entity")
    fields = []
    relationships = []
    lines = source.splitlines()
    annotations: list[str] = []
    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("@"):
            annotations.append(stripped)
            continue
        field = re.search(r"(?:private|protected|public)\s+([A-Za-z_]\w+(?:<[^>]+>)?)\s+([A-Za-z_]\w*)\s*;", stripped)
        if not field:
            if stripped and not stripped.startswith("//"):
                annotations = []
            continue
        data_type, fname = field.group(1), field.group(2)
        blob = " ".join(annotations)
        many = re.search(r"@(ManyToOne|OneToMany|OneToOne|ManyToMany)", blob)
        if many:
            relationships.append({
                "source": name, "attribute": fname, "target": data_type.split("<")[-1].rstrip(">"),
                "kind": many.group(1), "explicit": True, "evidence_status": "verified",
            })
        fields.append({
            "name": fname, "data_type": data_type, "primary_key": "@Id" in blob,
            "nullable": "nullable = false" not in blob and "@Id" not in blob,
            "unique": "unique = true" in blob or "@Id" in blob,
            "default": None, "foreign_key": None, "required": "nullable = false" in blob or "@Id" in blob,
            "evidence_status": "verified",
        })
        annotations = []
    return {
        "name": name, "class_name": class_match.group(1) if class_match else name, "kind": "table",
        "technology": "jpa", "start_line": line_of(source, class_match.start()) if class_match else 1,
        "end_line": len(lines), "fields": fields, "relationships": relationships,
        "evidence_status": "verified", "extraction_method": "jpa_annotation_scan", "file": path,
    }
