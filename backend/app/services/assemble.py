"""Turn parsed files into one structured analysis result."""

from __future__ import annotations

import re
from collections import defaultdict

from app.core.security import mask_secrets
from app.services.graph import build_dependencies
from app.services.routes import build_openapi, resolve_endpoints
from app.utils.parsing import file_hash, join_route

LIMITATIONS = [
    "Results come from static source analysis. Runtime behavior can differ when configuration or generated code changes.",
    "Architecture labels are inferred from structure unless a file explicitly documents the pattern.",
    "Execution flows are static approximations, not observed runtime traces.",
    "Languages outside the supported set receive file and technology detection only.",
    "A missing frontend call does not prove that a backend endpoint is unused.",
]

CODE_LANGS = {"python", "javascript", "typescript", "sql", "java", "go", "ruby", "php", "prisma", "css", "html", "scss"}
BUILTIN_CALLS = {
    "print", "len", "range", "str", "int", "dict", "list", "set", "tuple", "super", "isinstance",
    "enumerate", "zip", "map", "filter", "sorted", "min", "max", "sum", "open", "type", "bool",
    "float", "any", "all", "getattr", "setattr", "hasattr", "repr", "id", "next", "iter",
    "console", "require", "JSON", "Math", "Object", "Promise", "Array", "Date", "Error",
}


def assemble(scanned: list[dict], parsed: list[dict], skipped: list[dict], metadata: dict) -> dict:
    manifests = [item["manifest"] for item in parsed if item.get("manifest")]
    readmes = [item["readme"] for item in parsed if item.get("readme") and item["path"].lower().endswith(".md") and item["path"].rsplit("/", 1)[-1].lower().startswith("readme")]
    readme = readmes[0] if readmes else {}
    dependencies = build_dependencies(parsed, manifests)
    endpoints = resolve_endpoints(parsed)
    _attach_services(parsed, endpoints)
    entities, relationships, technologies = _database(parsed)
    roles = {item["path"]: _role(item, endpoints) for item in parsed}
    frameworks = _frameworks(parsed, manifests)
    flows = _flows(parsed, endpoints)
    features = _features(parsed, endpoints, entities)
    quality = _quality(scanned, parsed, dependencies)
    files = _public_files(parsed, roles)
    architecture = _architecture(parsed, roles, endpoints, features, dependencies)
    docs = _docs_check(readme, endpoints, frameworks, files, parsed)
    missing = _missing(parsed, endpoints, features, entities, dependencies)
    setup = _setup(parsed, manifests, readme, technologies)
    onboarding = _onboarding(files, endpoints, entities, architecture)
    languages = _languages(parsed)
    code_files = [item for item in parsed if item.get("language") in CODE_LANGS]
    semantic = [item for item in parsed if item.get("semantic")]
    parse_failures = [item for item in semantic if item.get("parse_error")]
    coverage_denom = len(semantic) or 1
    entry_points = _entry_points(parsed)
    description = (readme.get("summary") or "") or next((item.get("description") for item in manifests if item and item.get("description")), "") or ""
    name = metadata.get("name") or next((item.get("name") for item in manifests if item and item.get("name")), "") or "repository"
    findings = _summary_findings(quality, dependencies, missing, architecture)
    result = {
        "metadata": {
            **metadata,
            "name": name,
            "description": description,
        },
        "stats": {
            "files": len(parsed),
            "code_files": len(code_files),
            "lines_of_code": sum(item.get("nonblank") or 0 for item in code_files),
            "functions": sum(1 for item in parsed for symbol in item.get("symbols") or [] if symbol.get("kind") == "function"),
            "classes": sum(1 for item in parsed for symbol in item.get("symbols") or [] if symbol.get("kind") == "class"),
            "endpoints": len(endpoints),
            "entities": len(entities),
            "dependencies": len(dependencies["external"]),
            "internal_edges": len(dependencies["internal_edges"]),
        },
        "coverage": {
            "parsed_files": len(semantic) - len(parse_failures),
            "semantic_files": len(semantic),
            "ratio": round((len(semantic) - len(parse_failures)) / coverage_denom, 4),
            "unsupported_files": len([item for item in parsed if not item.get("semantic")]),
            "parse_errors": [{"file": item["path"], "message": item.get("parse_error"), "evidence_status": "verified"} for item in parse_failures],
        },
        "languages": languages,
        "frameworks": frameworks,
        "entry_points": entry_points,
        "files": files,
        "endpoints": endpoints,
        "openapi": build_openapi(name, endpoints),
        "database": {
            "technologies": technologies,
            "entities": entities,
            "relationships": relationships,
            "diagram": _er_diagram(entities, relationships),
        },
        "dependencies": dependencies,
        "architecture": architecture,
        "flows": flows,
        "features": features,
        "quality": quality,
        "documentation_check": docs,
        "missing_connections": missing,
        "setup": setup,
        "onboarding": onboarding,
        "findings": findings,
        "skipped": skipped,
        "limitations": LIMITATIONS,
    }
    return result


def _public_files(parsed: list[dict], roles: dict[str, dict]) -> list[dict]:
    public = []
    for item in parsed:
        role = roles[item["path"]]
        public.append({
            "path": item["path"],
            "language": item.get("language"),
            "lines": item.get("lines") or 0,
            "nonblank": item.get("nonblank") or 0,
            "hash": item.get("hash"),
            "parse_error": item.get("parse_error"),
            "semantic": bool(item.get("semantic")),
            "note": item.get("note"),
            "role": role["role"],
            "tags": role["tags"],
            "symbols": [
                {"name": symbol["name"], "kind": symbol["kind"], "start_line": symbol.get("start_line"), "end_line": symbol.get("end_line"), "complexity": symbol.get("complexity")}
                for symbol in item.get("symbols") or []
            ],
            "imports": [
                {"module": imp.get("module"), "local": imp.get("local"), "resolved": imp.get("resolved"), "kind": imp.get("kind"), "line": imp.get("line"), "evidence_status": imp.get("evidence_status") or "verified"}
                for imp in item.get("imports") or []
            ],
        })
    return public


def _role(item: dict, endpoints: list[dict]) -> dict:
    path = item["path"].lower()
    name = path.rsplit("/", 1)[-1]
    has_endpoint = any(endpoint["file"] == item["path"] for endpoint in endpoints)
    tags = []
    if any(token in path for token in ("auth", "jwt", "login")):
        tags.append("authentication")
    if "/middleware/" in path or "middleware" in name:
        role = "middleware"
    elif has_endpoint or "/routes/" in path or "/controllers/" in path or name == "urls.py":
        role = "controller"
    elif "/services/" in path or name.endswith("_service.py") or "service" in name:
        role = "service"
    elif "/models/" in path or item.get("entities"):
        role = "model"
    elif "/repositories/" in path or "/dao/" in path:
        role = "repository"
    elif "/migrations/" in path or path.endswith(".sql") or path.endswith(".prisma"):
        role = "database"
    elif name in {"config.py", "settings.py", "config.js"} or "/config/" in path or name.endswith(".env.example"):
        role = "configuration"
    elif "/tests/" in path or name.startswith("test_") or ".spec." in name or ".test." in name:
        role = "test"
    elif path.endswith((".jsx", ".tsx")) or "/components/" in path or "/pages/" in path or item.get("frontend_calls"):
        role = "frontend"
    else:
        role = "module"
    return {"role": role, "tags": tags}


def _frameworks(parsed: list[dict], manifests: list[dict]) -> list[dict]:
    found: dict[str, dict] = {}

    def add(name: str, file_name: str, method: str) -> None:
        record = found.setdefault(name, {"name": name, "files": [], "evidence_status": "verified", "extraction_method": method})
        if file_name not in record["files"]:
            record["files"].append(file_name)

    hint_names = {
        "fastapi": "FastAPI", "flask": "Flask", "django": "Django", "sqlalchemy": "SQLAlchemy",
        "express": "Express", "mongoose": "Mongoose", "react": "React", "prisma": "Prisma",
        "spring": "Spring", "jpa": "JPA", "node": "Node.js", "axios": "Axios",
    }
    for item in parsed:
        for hint in item.get("hints") or []:
            if hint in hint_names:
                add(hint_names[hint], item["path"], "import_or_syntax")
    for manifest in manifests:
        if manifest and manifest.get("kind") == "package.json":
            add("Node.js", "package.json", "package.json")
            for dep, label in (("react", "React"), ("express", "Express"), ("mongoose", "Mongoose"), ("axios", "Axios")):
                if dep in (manifest.get("dependencies") or []) or dep in (manifest.get("dev_dependencies") or []):
                    add(label, "package.json", "package.json")
    return list(found.values())


def _languages(parsed: list[dict]) -> list[dict]:
    counts: dict[str, int] = defaultdict(int)
    lines: dict[str, int] = defaultdict(int)
    for item in parsed:
        counts[item.get("language") or "other"] += 1
        lines[item.get("language") or "other"] += item.get("nonblank") or 0
    return [
        {"language": language, "files": counts[language], "lines": lines[language], "evidence_status": "verified"}
        for language in sorted(counts, key=lambda key: (-counts[key], key))
    ]


def _entry_points(parsed: list[dict]) -> list[dict]:
    names = {"main.py", "app.py", "manage.py", "server.js", "index.js", "main.jsx", "main.tsx", "app.jsx", "app.tsx"}
    points = []
    for item in parsed:
        base = item["path"].rsplit("/", 1)[-1].lower()
        verified = bool(item.get("apps")) or "FastAPI(" in "" or any(app.get("kind") in {"fastapi", "flask", "express", "spring"} for app in item.get("apps") or [])
        if base in names or item.get("apps"):
            points.append({
                "file": item["path"],
                "line": (item.get("apps") or [{}])[0].get("line") or 1,
                "evidence_status": "verified" if verified else "inferred",
                "extraction_method": "entry_point_name" if not verified else "application_object",
            })
    return points


def _attach_services(parsed: list[dict], endpoints: list[dict]) -> None:
    by_path = {item["path"]: item for item in parsed}
    for endpoint in endpoints:
        item = by_path.get(endpoint["file"])
        if not item:
            continue
        local = {}
        for imported in item.get("imports") or []:
            if imported.get("resolved"):
                local[imported.get("local")] = (imported["resolved"], imported.get("symbol") or imported.get("local"))
        services = []
        for call in endpoint.get("calls") or []:
            root = call["name"].split(".")[0]
            if root in local:
                services.append({
                    "name": call["name"], "file": local[root][0], "symbol": local[root][1],
                    "line": call.get("line"), "evidence_status": "verified",
                })
        endpoint["services"] = services
        for service in services:
            owner = by_path.get(service["file"])
            if not owner:
                continue
            for symbol in owner.get("symbols") or []:
                if symbol.get("name") not in {service.get("symbol"), service["name"].split(".")[-1]}:
                    continue
                for call in symbol.get("calls") or []:
                    if call.get("db"):
                        endpoint["database_operations"].append({
                            "operation": call.get("name"),
                            "target": call.get("target"),
                            "line": call.get("line"),
                            "evidence_status": "verified",
                            "file": service["file"],
                        })


def _database(parsed: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    entities = []
    for item in parsed:
        for entity in item.get("entities") or []:
            copied = {**entity, "file": item["path"]}
            entities.append(copied)
    names = {entity["name"] for entity in entities}
    class_names = {entity.get("class_name"): entity["name"] for entity in entities}
    relationships = []
    for entity in entities:
        for field in entity.get("fields") or []:
            foreign = field.get("foreign_key")
            if isinstance(foreign, str) and "." in foreign:
                table, column = foreign.split(".", 1)
                relationships.append({
                    "source": entity["name"], "target": table, "source_field": field["name"], "target_field": column,
                    "explicit": True, "evidence_status": "verified", "kind": "foreign_key", "file": entity["file"],
                })
            elif isinstance(foreign, str) and foreign:
                relationships.append({
                    "source": entity["name"], "target": class_names.get(foreign, foreign), "source_field": field["name"],
                    "target_field": None, "explicit": True, "evidence_status": "verified", "kind": "reference", "file": entity["file"],
                })
            elif field["name"].endswith("_id") and not foreign:
                stem = field["name"][:-3]
                for candidate in (stem, f"{stem}s", stem.rstrip("s")):
                    if candidate in names and candidate != entity["name"]:
                        relationships.append({
                            "source": entity["name"], "target": candidate, "source_field": field["name"], "target_field": "id",
                            "explicit": False, "evidence_status": "inferred", "kind": "name_match", "file": entity["file"],
                        })
                        break
        for relation in entity.get("relationships") or []:
            target = relation.get("target")
            relationships.append({
                "source": entity["name"],
                "target": class_names.get(target, target),
                "source_field": relation.get("attribute"),
                "target_field": relation.get("target_field"),
                "explicit": bool(relation.get("explicit", True)),
                "evidence_status": relation.get("evidence_status") or "verified",
                "kind": relation.get("kind") or "relationship",
                "file": entity["file"],
            })
    technologies = []
    seen = set()
    for entity in entities:
        tech = entity.get("technology")
        if tech and tech not in seen:
            seen.add(tech)
            technologies.append({"name": tech, "evidence_status": "verified", "extraction_method": entity.get("extraction_method")})
    return entities, relationships, technologies


def _er_diagram(entities: list[dict], relationships: list[dict]) -> dict:
    return {
        "nodes": [
            {
                "id": entity["name"],
                "label": entity["name"],
                "type": entity.get("kind") or "table",
                "technology": entity.get("technology"),
                "file": entity.get("file"),
                "start_line": entity.get("start_line"),
                "fields": entity.get("fields") or [],
                "evidence_status": entity.get("evidence_status") or "verified",
            }
            for entity in entities
        ],
        "edges": [
            {
                "id": f"{rel['source']}->{rel['target']}:{rel.get('source_field')}",
                "source": rel["source"],
                "target": rel["target"],
                "label": rel.get("kind"),
                "evidence_status": rel.get("evidence_status"),
                "explicit": rel.get("explicit"),
            }
            for rel in relationships
            if rel.get("source") and rel.get("target")
        ],
    }


def _flows(parsed: list[dict], endpoints: list[dict]) -> list[dict]:
    by_path = {item["path"]: item for item in parsed}
    flows = []
    for endpoint in endpoints:
        steps = [{
            "type": "route",
            "label": f"{endpoint['method']} {endpoint['path']}",
            "file": endpoint["file"],
            "start_line": endpoint["start_line"],
            "end_line": endpoint["end_line"],
            "evidence_status": "verified" if endpoint.get("prefix_status") != "unknown" else "unknown",
        }, {
            "type": "handler",
            "label": endpoint.get("handler") or "handler",
            "file": endpoint["file"],
            "start_line": endpoint["start_line"],
            "end_line": endpoint["end_line"],
            "evidence_status": "verified",
        }]
        seen = set()
        _expand_calls(endpoint.get("calls") or [], endpoint["file"], by_path, steps, seen, depth=0)
        for operation in endpoint.get("database_operations") or []:
            if not any(step["type"] == "database" and step["label"] == f"{operation.get('operation')} {operation.get('target') or ''}".strip() for step in steps):
                steps.append({
                    "type": "database",
                    "label": f"{operation.get('operation')} {operation.get('target') or ''}".strip(),
                    "file": endpoint["file"],
                    "start_line": operation.get("line") or endpoint["start_line"],
                    "end_line": operation.get("line") or endpoint["end_line"],
                    "evidence_status": operation.get("evidence_status") or "verified",
                })
        flows.append({
            "id": endpoint["id"],
            "title": f"{endpoint['method']} {endpoint['path']}",
            "endpoint_id": endpoint["id"],
            "note": "Static approximation recovered from source relationships. This is not an observed runtime trace.",
            "steps": steps,
            "mermaid": _sequence(endpoint, steps),
            "evidence_status": endpoint.get("evidence_status") or "verified",
        })
    return flows


def _expand_calls(calls, file_name, by_path, steps, seen, depth: int) -> None:
    if depth > 3:
        return
    for call in calls:
        name = call.get("name") or ""
        root = name.split(".")[0]
        if root in BUILTIN_CALLS or name in BUILTIN_CALLS:
            continue
        key = (file_name, name)
        if key in seen:
            continue
        seen.add(key)
        if call.get("db"):
            steps.append({
                "type": "database",
                "label": f"{name} {call.get('target') or ''}".strip(),
                "file": file_name,
                "start_line": call.get("line"),
                "end_line": call.get("line"),
                "evidence_status": "verified",
            })
            continue
        target = _resolve_call(by_path.get(file_name), name, by_path)
        if not target:
            steps.append({
                "type": "call",
                "label": name,
                "file": file_name,
                "start_line": call.get("line"),
                "end_line": call.get("line"),
                "evidence_status": "unknown",
            })
            continue
        function, owner = target
        steps.append({
            "type": "service" if "/services/" in owner or "service" in owner.rsplit("/", 1)[-1] else "call",
            "label": function["name"],
            "file": owner,
            "start_line": function.get("start_line"),
            "end_line": function.get("end_line"),
            "evidence_status": "verified",
        })
        _expand_calls(function.get("calls") or [], owner, by_path, steps, seen, depth + 1)


def _resolve_call(item: dict | None, name: str, by_path: dict):
    if not item:
        return None
    local = name.split(".")[0]
    for symbol in item.get("symbols") or []:
        if symbol.get("kind") == "function" and symbol.get("name") in {name, local}:
            return symbol, item["path"]
    for imported in item.get("imports") or []:
        if imported.get("local") == local and imported.get("resolved") in by_path:
            owner = by_path[imported["resolved"]]
            symbol_name = imported.get("symbol") or local
            for symbol in owner.get("symbols") or []:
                if symbol.get("name") == symbol_name or symbol.get("name") == name:
                    return symbol, owner["path"]
            return None
    return None


def _sequence(endpoint: dict, steps: list[dict]) -> str:
    lines = ["sequenceDiagram", "participant Client"]
    participants = []
    for step in steps:
        pid = _pid(step["label"])
        if pid not in participants:
            participants.append(pid)
            lines.append(f"participant {pid} as {_clean(step['label'])}")
    previous = "Client"
    first = True
    for step in steps:
        pid = _pid(step["label"])
        arrow = "->>" if step["evidence_status"] == "verified" else "-->>"
        label = _clean(step["label"] if not first else f"{endpoint['method']} {endpoint['path']}")
        if step["evidence_status"] == "unknown":
            label = f"{label} unresolved"
        lines.append(f"{previous}{arrow}{pid}: {label}")
        previous = pid
        first = False
    return "\n".join(lines)


def _pid(label: str) -> str:
    token = re.sub(r"[^A-Za-z0-9]", "", label)[:24] or "Step"
    if token[0].isdigit():
        token = "N" + token
    return token


def _clean(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_ ./{}:-]", "", label or "")[:80]


def _features(parsed: list[dict], endpoints: list[dict], entities: list[dict]) -> list[dict]:
    features = []
    matched_endpoints = set()
    for item in parsed:
        for call in item.get("frontend_calls") or []:
            endpoint = _match_endpoint(call, endpoints)
            feature = _feature_from_call(item, call, endpoint, entities)
            features.append(feature)
            if endpoint:
                matched_endpoints.add(endpoint["id"])
    for endpoint in endpoints:
        if endpoint["id"] in matched_endpoints:
            continue
        features.append(_feature_from_endpoint(endpoint, entities))
    return features


def _match_endpoint(call: dict, endpoints: list[dict]) -> dict | None:
    method = call.get("method") or "GET"
    path = call.get("path") or ""
    for endpoint in endpoints:
        if endpoint["method"] == method and _same_path(endpoint["path"], path) and endpoint.get("prefix_status") != "unknown":
            return endpoint
    return None


def _same_path(left: str, right: str) -> bool:
    def norm(value: str) -> str:
        value = (value or "/").rstrip("/") or "/"
        value = re.sub(r"\{[^}]+\}|:[A-Za-z_]\w*", "{}", value)
        return value
    return norm(left) == norm(right)


def _feature_from_call(item, call, endpoint, entities) -> dict:
    nodes = [{
        "id": f"fe:{item['path']}:{call.get('line')}",
        "type": "frontend",
        "label": item["path"].rsplit("/", 1)[-1],
        "file": item["path"],
        "start_line": call.get("line"),
        "end_line": call.get("line"),
        "evidence_status": call.get("evidence_status") or "verified",
    }]
    edges = []
    unknowns = []
    if endpoint:
        _append_backend(nodes, edges, endpoint, entities)
        edges.insert(0, {
            "id": f"edge:{nodes[0]['id']}->{endpoint['id']}",
            "source": nodes[0]["id"],
            "target": f"ep:{endpoint['id']}",
            "label": f"{call.get('method')} {call.get('path')}",
            "evidence_status": "verified" if call.get("evidence_status") == "verified" else "inferred",
        })
        status = "verified"
        name = f"{item['path'].rsplit('/', 1)[-1]} → {endpoint['method']} {endpoint['path']}"
    else:
        unknown_id = f"unknown:{item['path']}:{call.get('line')}"
        nodes.append({"id": unknown_id, "type": "unknown", "label": "No matching backend route", "evidence_status": "unknown"})
        edges.append({"id": f"edge:{nodes[0]['id']}->{unknown_id}", "source": nodes[0]["id"], "target": unknown_id, "label": call.get("path"), "evidence_status": "unknown"})
        unknowns.append({"description": f"No backend route matched {call.get('method')} {call.get('path')}.", "evidence_status": "unknown"})
        status = "unknown"
        name = f"{item['path'].rsplit('/', 1)[-1]} → {call.get('method')} {call.get('path')}"
    return {"id": nodes[0]["id"], "name": name, "evidence_status": status, "nodes": nodes, "edges": edges, "unknowns": unknowns, "endpoint": _endpoint_ref(endpoint)}


def _feature_from_endpoint(endpoint, entities) -> dict:
    nodes, edges = [], []
    _append_backend(nodes, edges, endpoint, entities)
    return {
        "id": f"ep-feature:{endpoint['id']}",
        "name": f"{endpoint['method']} {endpoint['path']}",
        "evidence_status": endpoint.get("evidence_status") or "verified",
        "nodes": nodes,
        "edges": edges,
        "unknowns": [],
        "endpoint": _endpoint_ref(endpoint),
    }


def _append_backend(nodes, edges, endpoint, entities) -> None:
    ep_id = f"ep:{endpoint['id']}"
    handler_id = f"handler:{endpoint['id']}"
    nodes.extend([
        {"id": ep_id, "type": "endpoint", "label": f"{endpoint['method']} {endpoint['path']}", "file": endpoint["file"], "start_line": endpoint["start_line"], "end_line": endpoint["end_line"], "evidence_status": "verified"},
        {"id": handler_id, "type": "handler", "label": endpoint.get("handler") or "handler", "file": endpoint["file"], "start_line": endpoint["start_line"], "end_line": endpoint["end_line"], "evidence_status": "verified"},
    ])
    edges.append({"id": f"{ep_id}->{handler_id}", "source": ep_id, "target": handler_id, "label": "handler", "evidence_status": "verified"})
    previous = handler_id
    for service in endpoint.get("services") or []:
        sid = f"svc:{service['file']}:{service['name']}"
        nodes.append({"id": sid, "type": "service", "label": service["name"], "file": service["file"], "start_line": service.get("line"), "end_line": service.get("line"), "evidence_status": "verified"})
        edges.append({"id": f"{previous}->{sid}", "source": previous, "target": sid, "label": "call", "evidence_status": "verified"})
        previous = sid
    targets = {op.get("target") for op in endpoint.get("database_operations") or [] if op.get("target")}
    for target in targets:
        entity = next((item for item in entities if item.get("class_name") == target or item.get("name") == target), None)
        mid = f"model:{target}"
        nodes.append({
            "id": mid, "type": "model", "label": target,
            "file": entity.get("file") if entity else endpoint["file"],
            "start_line": entity.get("start_line") if entity else endpoint["start_line"],
            "end_line": entity.get("end_line") if entity else endpoint["end_line"],
            "evidence_status": "verified" if entity else "inferred",
        })
        edges.append({"id": f"{previous}->{mid}", "source": previous, "target": mid, "label": "database operation", "evidence_status": "verified" if entity else "inferred"})
        if entity:
            did = f"db:{entity['name']}"
            nodes.append({"id": did, "type": "database", "label": entity["name"], "file": entity.get("file"), "start_line": entity.get("start_line"), "end_line": entity.get("end_line"), "evidence_status": "verified"})
            edges.append({"id": f"{mid}->{did}", "source": mid, "target": did, "label": entity.get("technology") or "database", "evidence_status": "verified"})


def _endpoint_ref(endpoint: dict | None) -> dict | None:
    if not endpoint:
        return None
    return {"id": endpoint["id"], "method": endpoint["method"], "path": endpoint["path"], "file": endpoint["file"], "start_line": endpoint["start_line"]}


def _architecture(parsed, roles, endpoints, features, dependencies) -> dict:
    groups: dict[str, list[str]] = defaultdict(list)
    auth_files = []
    for item in parsed:
        role = roles[item["path"]]["role"]
        if role in {"controller", "service", "model", "repository", "middleware", "frontend", "configuration", "database"}:
            groups[role].append(item["path"])
        if "authentication" in roles[item["path"]]["tags"]:
            auth_files.append(item["path"])
    nodes = []
    edges = []
    catalog = [
        ("frontend", "Frontend", "Files that render UI or issue HTTP calls."),
        ("controller", "Routes and controllers", "Files that declare HTTP handlers."),
        ("service", "Services", "Files under service modules imported by handlers."),
        ("model", "Models", "Files that declare data models or schemas."),
        ("database", "Database", "Migrations, SQL, or schema files."),
        ("middleware", "Middleware", "Files in middleware locations."),
        ("configuration", "Configuration", "Configuration and environment example files."),
        ("repository", "Repositories", "Files in repository or DAO locations."),
    ]
    for key, label, responsibility in catalog:
        files = groups.get(key) or []
        if not files:
            continue
        nodes.append({
            "id": f"role:{key}", "label": label, "type": key, "responsibility": responsibility,
            "files": files[:30], "file_count": len(files), "evidence_status": "verified",
            "extraction_method": "path_and_syntax",
        })
    if auth_files:
        nodes.append({
            "id": "role:authentication", "label": "Authentication", "type": "authentication",
            "responsibility": "Files whose paths or detected dependencies match authentication naming.",
            "files": auth_files[:30], "file_count": len(auth_files), "evidence_status": "inferred",
            "extraction_method": "name_heuristic",
        })
    external = [item["name"] for item in dependencies.get("external") or [] if item["name"] not in {"express", "react", "axios", "fastapi", "flask"}]
    if any(name in {"mongoose", "pymongo"} or "mongo" in name for name in external):
        pass
    linked = any(edge.get("evidence_status") == "verified" and edge["source"].startswith("fe:") for feature in features for edge in feature.get("edges") or [])
    if any(node["id"] == "role:frontend" for node in nodes) and any(node["id"] == "role:controller" for node in nodes) and linked:
        edges.append({"id": "frontend-controller", "source": "role:frontend", "target": "role:controller", "label": "Matched HTTP calls", "evidence_status": "verified"})
    if _imports_between(parsed, groups.get("controller") or [], groups.get("service") or []):
        edges.append({"id": "controller-service", "source": "role:controller", "target": "role:service", "label": "Imports", "evidence_status": "verified"})
    if _imports_between(parsed, groups.get("service") or [], groups.get("model") or []) or _imports_between(parsed, groups.get("controller") or [], groups.get("model") or []):
        source = "role:service" if any(node["id"] == "role:service" for node in nodes) and _imports_between(parsed, groups.get("service") or [], groups.get("model") or []) else "role:controller"
        if any(node["id"] == "role:model" for node in nodes) and any(node["id"] == source for node in nodes):
            edges.append({"id": f"{source}-model", "source": source, "target": "role:model", "label": "Imports", "evidence_status": "verified"})
    if any(endpoint.get("database_operations") for endpoint in endpoints) and any(node["id"] == "role:model" for node in nodes):
        source = "role:service" if any(node["id"] == "role:service" for node in nodes) else "role:controller"
        if any(node["id"] == source for node in nodes):
            edges.append({"id": f"{source}-database-use", "source": source, "target": "role:model", "label": "Database operations", "evidence_status": "verified"})
    classification, class_status = _classify(nodes, groups, parsed)
    return {
        "classification": classification,
        "classification_status": class_status,
        "summary": _architecture_summary(classification, class_status, nodes),
        "nodes": nodes,
        "edges": edges,
        "patterns": _patterns(nodes, groups),
    }


def _imports_between(parsed, sources, targets) -> bool:
    target_set = set(targets)
    by_path = {item["path"]: item for item in parsed}
    for source in sources:
        item = by_path.get(source)
        if not item:
            continue
        for imported in item.get("imports") or []:
            if imported.get("resolved") in target_set:
                return True
    return False


def _classify(nodes, groups, parsed) -> tuple[str, str]:
    ids = {node["id"] for node in nodes}
    frontend = "role:frontend" in ids
    controller = "role:controller" in ids
    service = "role:service" in ids
    model = "role:model" in ids
    if frontend and controller:
        return "client-server", "inferred"
    if controller and model and service:
        return "layered", "inferred"
    if controller and model and not service:
        return "MVC", "inferred"
    if controller:
        return "web service", "inferred"
    if frontend:
        return "frontend application", "inferred"
    if groups or any(symbol.get("kind") in {"function", "class"} for item in parsed for symbol in item.get("symbols") or []):
        return "library", "inferred"
    return "unknown", "unknown"


def _architecture_summary(classification: str, status: str, nodes: list[dict]) -> str:
    labels = ", ".join(node["label"] for node in nodes) or "no structural components"
    if status == "unknown":
        return "Architecture classification is unknown because the scanned files did not contain a recognized structure."
    return f"Inferred classification: {classification}. Detected components: {labels}. This classification is inferred from files, imports, and framework declarations."


def _patterns(nodes, groups) -> list[dict]:
    ids = {node["id"] for node in nodes}
    patterns = []
    if "role:frontend" in ids and "role:controller" in ids:
        patterns.append({"name": "Client-server", "evidence_status": "inferred", "reason": "Frontend files and HTTP handlers were both detected."})
    if {"role:controller", "role:service", "role:model"} <= ids:
        patterns.append({"name": "Layered architecture", "evidence_status": "inferred", "reason": "Controller, service, and model files were detected."})
    if "role:controller" in ids and "role:model" in ids and "role:frontend" not in ids:
        patterns.append({"name": "MVC", "evidence_status": "inferred", "reason": "Route handlers and models were detected. Views were not required to record this inference."})
    top_levels = {path.split("/")[0] for path in groups.get("controller") or []}
    if len(top_levels) >= 3:
        patterns.append({"name": "Modular monolith", "evidence_status": "inferred", "reason": "HTTP handlers are split across several top-level modules."})
    return patterns


def _quality(scanned: list[dict], parsed: list[dict], dependencies: dict) -> list[dict]:
    findings = []
    by_text = {item["path"]: item.get("text") or "" for item in scanned}
    for item in parsed:
        if (item.get("nonblank") or 0) > 400 and item.get("language") in CODE_LANGS:
            findings.append(_finding("large_file", "medium", f"{item['path']} has {item['nonblank']} non-blank lines.", item["path"], 1, 1, "line_count"))
        for symbol in item.get("symbols") or []:
            if symbol.get("kind") != "function":
                continue
            length = (symbol.get("end_line") or 0) - (symbol.get("start_line") or 0) + 1
            complexity = symbol.get("complexity")
            if isinstance(complexity, int) and complexity > 15:
                findings.append(_finding("complexity", "medium" if complexity <= 25 else "high", f"{symbol['name']} has cyclomatic complexity {complexity}.", item["path"], symbol.get("start_line"), symbol.get("end_line"), "cyclomatic_complexity"))
            elif length > 80:
                findings.append(_finding("large_function", "medium", f"{symbol['name']} spans {length} lines.", item["path"], symbol.get("start_line"), symbol.get("end_line"), "line_span"))
        text = by_text.get(item["path"]) or ""
        for match in re.finditer(r"(?i)\b(TODO|FIXME)\b[:\s]*(.{0,120})", text):
            line = text.count("\n", 0, match.start()) + 1
            findings.append(_finding("todo", "info", mask_secrets(match.group(0).strip())[:180], item["path"], line, line, "comment_scan"))
        for match in re.finditer(r"(?im)^.*(?:password|api[_-]?key|secret|token)\s*[=:].*$", text):
            raw = match.group(0)
            if re.search(r"['\"][^'\"]{8,}['\"]", raw) and "os.getenv" not in raw and "process.env" not in raw:
                line = text.count("\n", 0, match.start()) + 1
                findings.append(_finding("hardcoded_credential", "high", "Possible hardcoded credential. The value is masked.", item["path"], line, line, "credential_pattern", snippet=mask_secrets(raw.strip())[:180]))
        for match in re.finditer(r"(?i).*(select|insert|update|delete).*(%|\+|\{).*", text):
            line = text.count("\n", 0, match.start()) + 1
            findings.append(_finding("unsafe_sql", "high", "SQL text appears to be built with string concatenation, formatting, or interpolation.", item["path"], line, line, "sql_construction_pattern", snippet=mask_secrets(match.group(0).strip())[:180]))
        if re.search(r"allow_origins\s*=\s*\[\s*['\"]\*['\"]", text) or re.search(r"cors\(\s*\{\s*origin\s*:\s*['\"]\*['\"]", text):
            findings.append(_finding("permissive_cors", "medium", "A wildcard CORS origin was found.", item["path"], 1, 1, "config_pattern"))
        if re.search(r"(?m)^\s*DEBUG\s*=\s*True\b|debug\s*=\s*True", text):
            findings.append(_finding("debug_enabled", "low", "Debug mode is enabled in source.", item["path"], 1, 1, "config_pattern"))
    for cycle in dependencies.get("cycles") or []:
        findings.append(_finding("circular_dependency", "medium", "Circular import: " + " → ".join(cycle), cycle[0], 1, 1, "networkx_simple_cycles"))
    for node in dependencies.get("module_graph", {}).get("nodes") or []:
        if node.get("degree", 0) > 8:
            findings.append(_finding("coupling", "medium", f"Module {node['label']} has import degree {node['degree']}.", node["label"], 1, 1, "module_degree"))
    for item in parsed:
        if item.get("parse_error"):
            findings.append(_finding("parse_error", "info", item["parse_error"], item["path"], 1, 1, "parser"))
    return findings[:200]


def _finding(kind, severity, description, file_name, start, end, method, snippet=None) -> dict:
    return {
        "finding_type": kind,
        "severity": severity,
        "description": description,
        "source_file": file_name,
        "start_line": start or 1,
        "end_line": end or start or 1,
        "extraction_method": method,
        "evidence_status": "verified",
        "review_label": "Static finding requiring review, not a confirmed vulnerability.",
        "snippet": snippet,
        "remediation": _remediation(kind),
    }


def _remediation(kind: str) -> str:
    return {
        "large_file": "Split the file by responsibility so reviewers can trace one concern at a time.",
        "large_function": "Split the function into named helpers that the call graph can follow.",
        "complexity": "Reduce branching or extract helpers. The number is a static count, not a runtime profile.",
        "todo": "Resolve or track the comment outside the source if it still matters.",
        "hardcoded_credential": "Remove the literal, rotate the credential, and read it from an environment variable that is not committed.",
        "unsafe_sql": "Use bound parameters or the framework query API instead of building SQL text.",
        "permissive_cors": "Restrict allowed origins to the known application origins.",
        "debug_enabled": "Disable debug mode outside local development.",
        "circular_dependency": "Break the cycle by moving the shared symbol to a third module.",
        "coupling": "Reduce cross-module imports or introduce a narrower interface.",
        "parse_error": "Fix the syntax error so the file can be included in semantic analysis.",
    }.get(kind, "Review the referenced source before changing it.")


def _docs_check(readme: dict, endpoints, frameworks, files, parsed) -> dict:
    items = []
    detected = {(endpoint["method"], endpoint["path"].rstrip("/") or "/") for endpoint in endpoints if endpoint.get("prefix_status") != "unknown"}
    documented = {(item["method"], item["path"].rstrip("/") or "/") for item in readme.get("endpoints") or []}
    semantic_ok = not any(item.get("parse_error") for item in parsed if item.get("language") in {"python", "javascript", "typescript", "java"})
    if semantic_ok:
        for method, path in sorted(documented - detected):
            items.append({
                "kind": "endpoint_missing_in_source",
                "documented_claim": f"{method} {path}",
                "actual_finding": "No extracted handler matches this method and path.",
                "evidence_status": "verified",
                "suggestion": "Update the README or add the missing handler.",
                "evidence": [],
            })
    for method, path in sorted(detected - documented):
        if documented:
            items.append({
                "kind": "endpoint_missing_in_docs",
                "documented_claim": "Not listed in the README endpoint section.",
                "actual_finding": f"Detected {method} {path}.",
                "evidence_status": "inferred",
                "suggestion": "Document the endpoint if the README is meant to list the API. This is a possible gap, not proof the endpoint is private.",
                "evidence": [],
            })
    framework_names = {item["name"].lower() for item in frameworks}
    alias = {"spring": "spring", "django rest framework": "django", "django": "django", "rails": "rails", "react": "react", "express": "express", "fastapi": "fastapi", "flask": "flask", "mongoose": "mongoose", "sqlalchemy": "sqlalchemy", "prisma": "prisma"}
    if semantic_ok and readme:
        for tech in readme.get("technologies") or []:
            key = alias.get(tech.lower(), tech.lower())
            if key in {"postgresql", "mysql", "mongodb", "sqlite", "next.js", "vue", "angular"}:
                continue
            if key not in framework_names and tech.lower() not in framework_names:
                items.append({
                    "kind": "stack_mismatch",
                    "documented_claim": f"README mentions {tech}.",
                    "actual_finding": f"{tech} was not detected in parsed source or manifests.",
                    "evidence_status": "verified",
                    "suggestion": f"Remove the {tech} claim or add the implementation it refers to.",
                    "evidence": [],
                })
    present = {item["path"] for item in files}
    for ref in readme.get("referenced_files") or []:
        if "/" not in ref and "." not in ref:
            continue
        if ref not in present and not any(path.endswith("/" + ref) for path in present):
            items.append({
                "kind": "outdated_config",
                "documented_claim": f"README references `{ref}`.",
                "actual_finding": "That path was not found among analyzed files.",
                "evidence_status": "inferred",
                "suggestion": "Update the README path or add the referenced file.",
                "evidence": [],
            })
    return {"items": items, "readme_summary": readme.get("summary") or ""}


def _missing(parsed, endpoints, features, entities, dependencies) -> list[dict]:
    items = []
    for feature in features:
        for unknown in feature.get("unknowns") or []:
            items.append({
                "kind": "frontend_call_without_backend",
                "status": "verified" if unknown.get("evidence_status") == "unknown" else "possible",
                "description": unknown["description"],
                "evidence_status": "unknown",
                "evidence": [],
            })
    consumed = set()
    for feature in features:
        ref = feature.get("endpoint")
        if ref and any(node["type"] == "frontend" for node in feature.get("nodes") or []):
            consumed.add(ref["id"])
    if any(node for feature in features for node in feature.get("nodes") or [] if node["type"] == "frontend"):
        for endpoint in endpoints:
            if endpoint["id"] not in consumed and endpoint.get("prefix_status") != "unknown":
                items.append({
                    "kind": "no_detected_frontend_consumer",
                    "status": "possible",
                    "description": f"{endpoint['method']} {endpoint['path']} has no detected frontend caller. This does not mean the endpoint is unused.",
                    "evidence_status": "inferred",
                    "evidence": [{"file": endpoint["file"], "start_line": endpoint["start_line"]}],
                })
    for unresolved in dependencies.get("unresolved_imports") or []:
        items.append({
            "kind": "unresolved_import",
            "status": "verified",
            "description": f"{unresolved['file']} imports {unresolved['module']}, which did not resolve inside the repository.",
            "evidence_status": "verified",
            "evidence": [{"file": unresolved["file"], "start_line": unresolved.get("line")}],
        })
    defined = []
    referenced = set()
    for item in parsed:
        for symbol in item.get("symbols") or []:
            if symbol.get("kind") == "function":
                defined.append((item["path"], symbol))
        for symbol in item.get("symbols") or []:
            for call in symbol.get("calls") or []:
                referenced.add(call.get("name", "").split(".")[0])
        for endpoint in endpoints:
            if endpoint["file"] == item["path"]:
                referenced.add(endpoint.get("handler"))
    for file_name, symbol in defined:
        if symbol["name"] in referenced or symbol["name"].split(".")[-1] in referenced:
            continue
        if file_name.rsplit("/", 1)[-1] in {"main.py", "app.py", "index.js", "server.js"}:
            continue
        items.append({
            "kind": "possible_unused_function",
            "status": "possible",
            "description": f"{symbol['name']} in {file_name} has no detected internal caller. Dynamic or external use would not appear here.",
            "evidence_status": "inferred",
            "evidence": [{"file": file_name, "start_line": symbol.get("start_line")}],
        })
    imported_files = {edge["target"] for edge in dependencies.get("internal_edges") or []}
    for entity in entities:
        if entity.get("file") and entity["file"] not in imported_files and not any(endpoint["file"] == entity["file"] for endpoint in endpoints):
            items.append({
                "kind": "possible_unused_model",
                "status": "possible",
                "description": f"{entity.get('class_name') or entity['name']} has no detected importers. It may still be used dynamically.",
                "evidence_status": "inferred",
                "evidence": [{"file": entity.get("file"), "start_line": entity.get("start_line")}],
            })
    declared = set()
    used = set()
    for item in parsed:
        for env in item.get("env_vars") or []:
            if env.get("source") == "env_example":
                declared.add(env["name"])
            else:
                used.add(env["name"])
    for name in sorted(used - declared):
        items.append({
            "kind": "missing_config_var",
            "status": "possible",
            "description": f"{name} is read from the environment but is not listed in an analyzed .env example.",
            "evidence_status": "inferred",
            "evidence": [],
        })
    return items[:200]


def _setup(parsed, manifests, readme, technologies) -> dict:
    install = []
    start = []
    languages = []
    ports = []
    env_vars = []
    seen_env = set()
    for item in parsed:
        for env in item.get("env_vars") or []:
            if env["name"] in seen_env:
                continue
            seen_env.add(env["name"])
            env_vars.append({"name": env["name"], "status": "extracted", "file": item["path"], "line": env.get("line"), "evidence_status": "verified"})
    for manifest in manifests:
        if not manifest:
            continue
        if manifest.get("kind") == "requirements.txt":
            install.append({"command": "pip install -r requirements.txt", "status": "suggested", "evidence_status": "inferred", "reason": "requirements.txt exists."})
            languages.append({"name": "Python", "version": None, "status": "inferred", "evidence_status": "inferred"})
        if manifest.get("kind") == "pyproject.toml":
            if manifest.get("requires_python"):
                languages.append({"name": "Python", "version": manifest["requires_python"], "status": "extracted", "evidence_status": "verified"})
            install.append({"command": "pip install .", "status": "suggested", "evidence_status": "inferred", "reason": "pyproject.toml exists."})
        if manifest.get("kind") == "package.json":
            install.append({"command": "npm install", "status": "suggested", "evidence_status": "inferred", "reason": "package.json exists."})
            engines = manifest.get("engines") or {}
            if engines.get("node"):
                languages.append({"name": "Node.js", "version": engines["node"], "status": "extracted", "evidence_status": "verified"})
            else:
                languages.append({"name": "Node.js", "version": None, "status": "inferred", "evidence_status": "inferred"})
            for script, command in (manifest.get("scripts") or {}).items():
                if script in {"start", "dev", "serve"}:
                    start.append({"command": f"npm run {script}", "status": "extracted", "evidence_status": "verified", "detail": command})
    for command in readme.get("commands") or []:
        lower = command.lower()
        bucket = install if any(token in lower for token in ("install", "pip ", "npm ")) else start
        status = "extracted"
        bucket.append({"command": command, "status": status, "evidence_status": "verified", "reason": "Command text found in README."})
        port = re.search(r"--port\s+(\d+)|:(\d{2,5})\b", command)
        if port:
            ports.append({"port": int(port.group(1) or port.group(2)), "status": "extracted", "evidence_status": "verified"})
    for item in parsed:
        text = item.get("text") or ""
        for match in re.finditer(r"\.(?:listen|run)\(\s*(\d{2,5})", text):
            ports.append({"port": int(match.group(1)), "status": "extracted", "evidence_status": "verified", "file": item["path"]})
    present = {item["path"] for item in parsed}
    missing = []
    if any(item.get("language") == "javascript" for item in parsed) and "package.json" not in present and not any(path.endswith("package.json") for path in present):
        missing.append({"file": "package.json", "evidence_status": "inferred", "description": "JavaScript files were found without a package.json manifest."})
    return {
        "languages": _unique_langs(languages),
        "package_managers": _managers(install),
        "install_commands": _unique_commands(install),
        "start_commands": _unique_commands(start),
        "env_vars": env_vars,
        "database": {"technologies": technologies, "note": "No database connection is opened by RepoLense."},
        "ports": _unique_ports(ports),
        "missing_files": missing,
        "warnings": ["Extracted and suggested commands are displayed only. RepoLense does not execute them."],
    }


def _unique_langs(items):
    seen = set()
    result = []
    for item in items:
        if item["name"] in seen:
            continue
        seen.add(item["name"])
        result.append(item)
    return result


def _unique_commands(items):
    seen = set()
    result = []
    for item in items:
        if item["command"] in seen:
            continue
        seen.add(item["command"])
        result.append(item)
    return result


def _unique_ports(items):
    seen = set()
    result = []
    for item in items:
        if item["port"] in seen:
            continue
        seen.add(item["port"])
        result.append(item)
    return result


def _managers(install) -> list[str]:
    text = " ".join(item["command"] for item in install)
    found = []
    for name in ("pip", "npm", "pnpm", "yarn"):
        if name in text and name not in found:
            found.append(name)
    return found


def _onboarding(files, endpoints, entities, architecture) -> list[dict]:
    steps = []

    def add(step_id, title, reason, matches) -> None:
        chosen = []
        for item in files:
            if matches(item) and len(chosen) < 6:
                chosen.append({"path": item["path"], "start_line": 1})
        if chosen or step_id == "intro":
            steps.append({"id": step_id, "title": title, "reason": reason, "files": chosen, "evidence_status": "inferred"})

    add("intro", "Project introduction", "Start with the repository description and README.", lambda item: item["path"].lower().rsplit("/", 1)[-1].startswith("readme"))
    add("entry", "Entry points", "These files create the application object or match known entry names.", lambda item: item["path"].rsplit("/", 1)[-1].lower() in {"main.py", "app.py", "server.js", "index.js", "main.jsx", "main.tsx"})
    add("config", "Configuration", "Configuration files and environment examples show required settings.", lambda item: item["role"] == "configuration")
    add("models", "Database models", "Model files declare the persisted structure.", lambda item: item["role"] in {"model", "database"} or item["path"] in {entity.get("file") for entity in entities})
    add("auth", "Authentication flow", "These files matched authentication paths or middleware.", lambda item: "authentication" in item.get("tags", []) or item["role"] == "middleware")
    add("services", "Core business logic", "Service modules are imported by handlers or grouped by name.", lambda item: item["role"] == "service")
    add("api", "API integration", "Route files declare the HTTP surface.", lambda item: item["role"] == "controller")
    add("frontend", "Frontend components", "UI files and API client calls show how the interface talks to the backend.", lambda item: item["role"] == "frontend")
    add("tests", "Testing structure", "Tests show the behavior the authors chose to lock down.", lambda item: item["role"] == "test")
    if not steps:
        steps.append({"id": "intro", "title": "Project introduction", "reason": "No README or entry point was detected.", "files": [], "evidence_status": "unknown"})
    return steps


def _summary_findings(quality, dependencies, missing, architecture) -> list[dict]:
    items = [{
        "finding_type": "architecture",
        "description": architecture["summary"],
        "evidence_status": architecture["classification_status"],
        "source_file": (architecture["nodes"][0]["files"][0] if architecture["nodes"] and architecture["nodes"][0].get("files") else None),
        "start_line": 1,
        "end_line": 1,
        "extraction_method": "architecture_recovery",
    }]
    if dependencies.get("cycles"):
        items.append({
            "finding_type": "circular_dependency",
            "description": f"{len(dependencies['cycles'])} circular import group(s) detected.",
            "evidence_status": "verified",
            "source_file": dependencies["cycles"][0][0],
            "start_line": 1,
            "end_line": 1,
            "extraction_method": "networkx_simple_cycles",
        })
    high = [item for item in quality if item["severity"] == "high"]
    if high:
        items.append({
            "finding_type": "quality",
            "description": f"{len(high)} high-severity static finding(s) require review.",
            "evidence_status": "verified",
            "source_file": high[0]["source_file"],
            "start_line": high[0]["start_line"],
            "end_line": high[0]["end_line"],
            "extraction_method": "quality_analyzer",
        })
    verified_gaps = [item for item in missing if item["kind"] == "frontend_call_without_backend"]
    if verified_gaps:
        items.append({
            "finding_type": "missing_connection",
            "description": verified_gaps[0]["description"],
            "evidence_status": "unknown",
            "source_file": None,
            "start_line": 1,
            "end_line": 1,
            "extraction_method": "feature_tracer",
        })
    return items
