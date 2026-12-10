"""Impact simulation and snapshot comparison. Neither function modifies a repository."""

from __future__ import annotations

from collections import defaultdict, deque


def analyze_impact(result: dict, file_name: str, symbol: str | None = None) -> dict:
    files = {item["path"] for item in result.get("files") or []}
    if file_name not in files:
        return {"error": "The file is not part of this analysis.", "evidence_status": "unknown"}
    edges = result.get("dependencies", {}).get("internal_edges") or []
    reverse: dict[str, set[str]] = defaultdict(set)
    symbol_reverse: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        reverse[edge["target"]].add(edge["source"])
        for name in edge.get("symbols") or []:
            if name:
                symbol_reverse[f"{edge['target']}::{name}"].add(edge["source"])
    if symbol:
        direct = set(symbol_reverse.get(f"{file_name}::{symbol}", set()))
        status = "verified" if direct else "inferred"
        if not direct:
            direct = set(reverse.get(file_name, set()))
    else:
        direct = set(reverse.get(file_name, set()))
        status = "verified"
    transitive = set()
    queue = deque(direct)
    while queue:
        current = queue.popleft()
        if current in transitive or current == file_name:
            continue
        transitive.add(current)
        for parent in reverse.get(current, set()):
            if parent not in transitive:
                queue.append(parent)
    closure = set(transitive) | {file_name}
    endpoints = []
    for endpoint in result.get("endpoints") or []:
        service_files = {service.get("file") for service in endpoint.get("services") or []}
        if endpoint.get("file") in closure or service_files & closure:
            endpoints.append({
                "method": endpoint["method"], "path": endpoint["path"], "file": endpoint["file"],
                "start_line": endpoint["start_line"], "evidence_status": "inferred",
            })
    frontend = []
    for feature in result.get("features") or []:
        for node in feature.get("nodes") or []:
            if node.get("type") == "frontend" and any(ep["path"] == (feature.get("endpoint") or {}).get("path") and ep["method"] == (feature.get("endpoint") or {}).get("method") for ep in endpoints):
                frontend.append({"file": node.get("file"), "line": node.get("start_line"), "evidence_status": "inferred"})
    models = []
    for entity in result.get("database", {}).get("entities") or []:
        if entity.get("file") in closure:
            models.append({"name": entity["name"], "file": entity["file"], "start_line": entity.get("start_line"), "evidence_status": "verified"})
    tests = [
        {"file": path, "evidence_status": "inferred"}
        for path in sorted(transitive)
        if "/tests/" in path or path.rsplit("/", 1)[-1].startswith("test_") or ".spec." in path or ".test." in path
    ]
    level, reason = _level(len(direct), len(transitive), len(endpoints), result, file_name)
    return {
        "file": file_name,
        "symbol": symbol,
        "evidence_status": status,
        "direct_dependents": sorted(direct),
        "transitive_dependents": sorted(transitive),
        "endpoints": endpoints,
        "frontend": _unique_files(frontend),
        "models": models,
        "tests": tests,
        "impact": level,
        "reason": reason,
        "note": "This is a potential static impact simulation. No repository file was modified.",
    }


def _level(direct: int, transitive: int, endpoints: int, result: dict, file_name: str) -> tuple[str, str]:
    central = {item["file"] for item in (result.get("dependencies", {}).get("central") or [])[:3]}
    central_note = " The file is among the most connected files." if file_name in central else ""
    if endpoints >= 3 or transitive >= 12 or direct >= 8:
        level = "high"
    elif endpoints >= 1 or transitive >= 4 or direct >= 3:
        level = "medium"
    else:
        level = "low"
    reason = (
        f"Potential impact is {level} because the static graph shows {direct} direct dependent(s), "
        f"{transitive} transitive dependent(s), and {endpoints} reachable API endpoint(s)."
        f"{central_note}"
    )
    return level, reason


def _unique_files(items: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for item in items:
        if not item.get("file") or item["file"] in seen:
            continue
        seen.add(item["file"])
        result.append(item)
    return result


def compare_results(left: dict, right: dict) -> dict:
    left_files = {item["path"]: item.get("hash") for item in left.get("files") or []}
    right_files = {item["path"]: item.get("hash") for item in right.get("files") or []}
    left_eps = {_ep_key(item): item for item in left.get("endpoints") or []}
    right_eps = {_ep_key(item): item for item in right.get("endpoints") or []}
    left_entities = {_entity_key(item): item for item in left.get("database", {}).get("entities") or []}
    right_entities = {_entity_key(item): item for item in right.get("database", {}).get("entities") or []}
    left_deps = {item["name"] for item in left.get("dependencies", {}).get("external") or []}
    right_deps = {item["name"] for item in right.get("dependencies", {}).get("external") or []}
    left_arch = {node["id"] for node in left.get("architecture", {}).get("nodes") or []}
    right_arch = {node["id"] for node in right.get("architecture", {}).get("nodes") or []}
    metrics = {}
    for key, label in (
        ("lines_of_code", "lines_of_code"),
        ("files", "files"),
        ("endpoints", "endpoints"),
        ("entities", "entities"),
        ("dependencies", "dependencies"),
    ):
        before = (left.get("stats") or {}).get(key) or 0
        after = (right.get("stats") or {}).get(key) or 0
        metrics[label] = {"before": before, "after": after, "delta": after - before}
    return {
        "left_commit": (left.get("metadata") or {}).get("commit_hash"),
        "right_commit": (right.get("metadata") or {}).get("commit_hash"),
        "files": {
            "added": sorted(set(right_files) - set(left_files)),
            "removed": sorted(set(left_files) - set(right_files)),
            "modified": sorted(path for path in set(left_files) & set(right_files) if left_files[path] != right_files[path]),
        },
        "endpoints": {
            "added": [_public_ep(right_eps[key]) for key in sorted(set(right_eps) - set(left_eps))],
            "removed": [_public_ep(left_eps[key]) for key in sorted(set(left_eps) - set(right_eps))],
            "modified": [
                _public_ep(right_eps[key])
                for key in sorted(set(left_eps) & set(right_eps))
                if (left_eps[key].get("file"), left_eps[key].get("handler")) != (right_eps[key].get("file"), right_eps[key].get("handler"))
            ],
        },
        "database": {
            "added": sorted(set(right_entities) - set(left_entities)),
            "removed": sorted(set(left_entities) - set(right_entities)),
            "modified": sorted(
                key for key in set(left_entities) & set(right_entities)
                if _entity_signature(left_entities[key]) != _entity_signature(right_entities[key])
            ),
        },
        "dependencies": {
            "added": sorted(right_deps - left_deps),
            "removed": sorted(left_deps - right_deps),
        },
        "architecture": {
            "added": sorted(right_arch - left_arch),
            "removed": sorted(left_arch - right_arch),
        },
        "metrics": metrics,
        "evidence_status": "verified",
    }


def _ep_key(endpoint: dict) -> tuple:
    return (endpoint.get("method"), endpoint.get("path"))


def _public_ep(endpoint: dict) -> dict:
    return {"method": endpoint.get("method"), "path": endpoint.get("path"), "file": endpoint.get("file"), "handler": endpoint.get("handler")}


def _entity_key(entity: dict) -> str:
    return entity.get("name") or ""


def _entity_signature(entity: dict) -> tuple:
    return tuple((field.get("name"), field.get("data_type")) for field in entity.get("fields") or [])
