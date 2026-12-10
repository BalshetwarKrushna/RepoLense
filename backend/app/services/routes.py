"""Resolve framework routes, including router prefixes and mounts."""

from __future__ import annotations

from app.utils.parsing import join_route, resolve_js_spec, resolve_python_module

_QUERY_TYPES = {"int", "str", "float", "bool", "bytes", "Decimal", "date", "datetime"}


def resolve_endpoints(files: list[dict]) -> list[dict]:
    paths = {item["path"] for item in files}
    by_path = {item["path"]: item for item in files}
    schemas = {}
    for item in files:
        for schema in item.get("schemas") or []:
            schemas.setdefault(schema["name"], schema)
    endpoints: list[dict] = []
    endpoints.extend(_python_and_express(files, paths, by_path, schemas))
    for item in files:
        if item.get("language") == "java":
            for route in item.get("endpoints") or []:
                endpoints.append(_finalize(route, item, route.get("resolved_path") or route.get("path") or "/", schemas, "verified"))
    return _dedupe(endpoints)


def _python_and_express(files, paths, by_path, schemas) -> list[dict]:
    found = []
    for kind in ("python", "express"):
        nodes = {}
        children: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
        roots = []
        for item in files:
            if not _supports(item, kind):
                continue
            for app in item.get("apps") or []:
                if _kind_of(app.get("kind"), kind):
                    roots.append((item["path"], app["name"]))
                    nodes[(item["path"], app["name"])] = ""
            for router in item.get("routers") or []:
                if kind == "express" or _kind_of(router.get("kind"), kind):
                    nodes[(item["path"], router["name"])] = router.get("prefix") or ""
            for include in item.get("includes") or []:
                if kind == "express" and include.get("kind") != "express":
                    continue
                if kind == "python" and include.get("kind") == "express":
                    continue
                target = _resolve_target(item, include.get("target") or "", paths, by_path, kind)
                parent = _local_or_import(item, include.get("parent") or "", paths, kind)
                if not target or not parent:
                    continue
                children.setdefault(parent, []).append((target[0], target[1], include.get("prefix") or ""))
        visited = set()

        def walk(file_name: str, name: str, incoming: str) -> None:
            key = (file_name, name)
            if key in visited:
                return
            visited.add(key)
            own = nodes.get(key, "")
            base = join_route(incoming, own)
            item = by_path.get(file_name)
            if item:
                for route in item.get("endpoints") or []:
                    if route.get("router_name") != name or route.get("extraction_method") == "django_urlpatterns":
                        continue
                    if kind == "express" and route.get("extraction_method") != "express_route_scan":
                        continue
                    if kind == "python" and route.get("extraction_method") == "express_route_scan":
                        continue
                    for method in route.get("methods") or ["GET"]:
                        found.append(_finalize({**route, "methods": [method]}, item, join_route(base, route.get("path") or "/"), schemas, "verified"))
            for child_file, child_name, extra in children.get(key, []):
                walk(child_file, child_name, join_route(base, extra))

        for root_file, root_name in roots:
            walk(root_file, root_name, "")
        for key, own in nodes.items():
            if key in visited or key in roots:
                continue
            item = by_path.get(key[0])
            if not item:
                continue
            for route in item.get("endpoints") or []:
                if route.get("router_name") != key[1]:
                    continue
                for method in route.get("methods") or ["GET"]:
                    record = _finalize({**route, "methods": [method]}, item, join_route(own, route.get("path") or "/"), schemas, "unknown")
                    record["note"] = "Router prefix was extracted, but no application mount was found."
                    found.append(record)
        if kind == "python":
            for item in files:
                for route in item.get("endpoints") or []:
                    if route.get("extraction_method") != "django_urlpatterns":
                        continue
                    for method in route.get("methods") or ["GET"]:
                        found.append(_finalize({**route, "methods": [method]}, item, route.get("path") or "/", schemas, "inferred"))
    return found


def _supports(item: dict, kind: str) -> bool:
    if kind == "python":
        return item.get("language") == "python"
    return item.get("language") in {"javascript", "typescript"}


def _kind_of(value: str | None, kind: str) -> bool:
    if kind == "express":
        return value in {"express", "express_router", None}
    return value in {"fastapi", "flask", None}


def _local_or_import(item, name, paths, kind):
    if not name:
        return None
    if any(router.get("name") == name for router in item.get("routers") or []) or any(app.get("name") == name for app in item.get("apps") or []):
        return item["path"], name
    return _resolve_target(item, name, paths, {item["path"]: item}, kind)


def _resolve_target(item, local_name, paths, by_path, kind):
    for imported in item.get("imports") or []:
        if imported.get("local") != local_name:
            continue
        if item.get("language") == "python":
            resolved = resolve_python_module(item["path"], imported.get("module") or "", int(imported.get("level") or 0), paths)
            symbol = imported.get("symbol") or "router"
        else:
            resolved = resolve_js_spec(item["path"], imported.get("module") or "", paths)
            symbol = imported.get("symbol")
        if not resolved or resolved not in by_path and resolved not in paths:
            return None
        target = by_path.get(resolved)
        if target is None:
            return resolved, symbol or "router"
        if not symbol:
            routers = target.get("routers") or []
            symbol = routers[0]["name"] if routers else "router"
        return resolved, symbol
    return None


def _finalize(route: dict, item: dict, path: str, schemas: dict, prefix_status: str) -> dict:
    method = (route.get("methods") or ["GET"])[0]
    path_params = []
    query_params = []
    body_fields = []
    for param in route.get("params") or []:
        if param.get("kind") == "path":
            path_params.append({
                "name": param["name"], "data_type": param.get("annotation") or "unknown",
                "evidence_status": param.get("evidence_status") or "verified",
            })
        elif param.get("kind") == "body":
            body_fields.append({
                "name": param["name"], "data_type": param.get("annotation") or "unknown",
                "evidence_status": "verified",
            })
        elif param.get("kind") == "candidate":
            schema = schemas.get(param.get("annotation") or "")
            if schema:
                body_fields.extend({
                    "name": field["name"], "data_type": field.get("data_type") or "unknown",
                    "required": field.get("required", True), "evidence_status": "verified",
                } for field in schema.get("fields") or [])
            elif param.get("annotation") in _QUERY_TYPES or param.get("default"):
                query_params.append({
                    "name": param["name"], "data_type": param.get("annotation") or "unknown",
                    "evidence_status": "inferred" if param.get("annotation") not in _QUERY_TYPES else "verified",
                })
            else:
                query_params.append({
                    "name": param["name"], "data_type": param.get("annotation") or "unknown", "evidence_status": "unknown",
                })
    status = route.get("status_code")
    if status is None:
        status = 201 if method == "POST" else 200
        status_state = "inferred"
    else:
        status_state = route.get("status_code_status") or "verified"
    return {
        "id": f"{method} {path} {item['path']}:{route.get('start_line')}",
        "method": method,
        "path": path,
        "raw_path": route.get("raw_path") or path,
        "handler": route.get("handler"),
        "controller": route.get("controller") or item["path"],
        "file": item["path"],
        "start_line": route.get("start_line"),
        "end_line": route.get("end_line"),
        "path_params": path_params,
        "query_params": query_params,
        "body_fields": body_fields,
        "response_model": route.get("response_model"),
        "response_status": "verified" if route.get("response_model") else "unknown",
        "status_codes": [{"code": status, "evidence_status": status_state}],
        "auth": route.get("auth") or [],
        "calls": route.get("calls") or [],
        "services": [],
        "database_operations": [
            {"operation": call.get("name"), "target": call.get("target"), "line": call.get("line"), "evidence_status": "verified"}
            for call in route.get("calls") or [] if call.get("db")
        ],
        "evidence_status": route.get("evidence_status") or "verified",
        "extraction_method": route.get("extraction_method") or "static",
        "prefix_status": prefix_status,
        "method_status": route.get("method_status") or "verified",
        "language": item.get("language"),
    }


def _dedupe(endpoints: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for endpoint in endpoints:
        key = (endpoint["method"], endpoint["path"], endpoint["file"], endpoint["start_line"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(endpoint)
    return unique


def build_openapi(name: str, endpoints: list[dict]) -> dict:
    paths: dict[str, dict] = {}
    for endpoint in endpoints:
        if endpoint.get("prefix_status") == "unknown":
            continue
        path_item = paths.setdefault(endpoint["path"], {})
        parameters = []
        for param in endpoint["path_params"]:
            parameters.append({
                "name": param["name"], "in": "path", "required": True,
                "schema": {"type": _oas_type(param.get("data_type")), "x-evidence-status": param["evidence_status"]},
            })
        for param in endpoint["query_params"]:
            parameters.append({
                "name": param["name"], "in": "query", "required": False,
                "schema": {"type": _oas_type(param.get("data_type")), "x-evidence-status": param["evidence_status"]},
            })
        operation = {
            "operationId": f"{endpoint['method'].lower()}_{endpoint['handler']}",
            "x-source-file": endpoint["file"],
            "x-source-line": endpoint["start_line"],
            "x-evidence-status": endpoint["evidence_status"],
            "x-incomplete": endpoint["response_status"] != "verified" or not endpoint["body_fields"],
            "parameters": parameters,
            "responses": {
                str(code["code"]): {
                    "description": "Status extracted from source." if code["evidence_status"] == "verified" else "Status was not declared. Default is incomplete.",
                    "x-evidence-status": code["evidence_status"],
                }
                for code in endpoint["status_codes"]
            },
        }
        if endpoint["body_fields"]:
            operation["requestBody"] = {
                "required": True,
                "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        field["name"]: {"type": _oas_type(field.get("data_type")), "x-evidence-status": field["evidence_status"]}
                        for field in endpoint["body_fields"]
                    },
                    "x-evidence-status": "verified",
                }}},
            }
        else:
            operation["requestBody"] = {
                "required": False,
                "content": {"application/json": {"schema": {"type": "object", "x-evidence-status": "unknown", "description": "Request schema was not extracted."}}},
                "x-evidence-status": "unknown",
            } if endpoint["method"] in {"POST", "PUT", "PATCH"} else None
        if operation["requestBody"] is None:
            operation.pop("requestBody")
        path_item[endpoint["method"].lower()] = operation
    return {
        "openapi": "3.0.3",
        "info": {"title": name or "Repository", "version": "extracted", "description": "Draft generated from static extraction. Incomplete schemas are marked and were not invented."},
        "paths": paths,
        "x-repolense": "Draft OpenAPI. Unknown fields are explicit.",
    }


def _oas_type(value: str | None) -> str:
    mapping = {"int": "integer", "Integer": "integer", "float": "number", "bool": "boolean", "str": "string", "String": "string"}
    return mapping.get(value or "", "string")
