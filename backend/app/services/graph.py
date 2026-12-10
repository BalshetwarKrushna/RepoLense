"""Import graph, cycles, and coupling using NetworkX."""

from __future__ import annotations

from collections import defaultdict

import networkx as nx

from app.utils.parsing import resolve_js_spec, resolve_python_module, stdlib_names

NODE_BUILTINS = {
    "fs", "path", "http", "https", "url", "crypto", "util", "stream", "events", "os",
    "child_process", "buffer", "process", "module", "assert", "net", "querystring",
}


def build_dependencies(files: list[dict], manifests: list[dict]) -> dict:
    paths = {item["path"] for item in files}
    graph = nx.DiGraph()
    external = defaultdict(lambda: {"name": "", "files": set(), "evidence_status": "verified"})
    declared = set()
    for manifest in manifests:
        for name in manifest.get("dependencies") or []:
            declared.add(_pkg(name))
        for name in manifest.get("dev_dependencies") or []:
            declared.add(_pkg(name))
    unresolved = []
    edges = []
    for item in files:
        if item.get("language") not in {"python", "javascript", "typescript", "java"}:
            continue
        graph.add_node(item["path"])
        for imported in item.get("imports") or []:
            module = imported.get("module") or ""
            if not module:
                continue
            resolved = None
            if item["language"] == "python":
                resolved = resolve_python_module(item["path"], module, int(imported.get("level") or 0), paths)
                top = module.split(".")[0]
                internal = resolved is not None
                stdlib = top in stdlib_names() and not internal
            else:
                resolved = resolve_js_spec(item["path"], module, paths) if module.startswith(".") else None
                top = module.split("/")[0]
                if top.startswith("@"):
                    parts = module.split("/")
                    top = "/".join(parts[:2]) if len(parts) > 1 else top
                internal = resolved is not None
                stdlib = top in NODE_BUILTINS
            imported["resolved"] = resolved
            if internal and resolved:
                imported["kind"] = "internal"
                imported["evidence_status"] = "verified"
                graph.add_edge(item["path"], resolved)
                edges.append({
                    "source": item["path"], "target": resolved, "kind": "import",
                    "symbols": [imported.get("symbol")] if imported.get("symbol") else [],
                    "line": imported.get("line"), "evidence_status": "verified",
                })
            elif stdlib:
                imported["kind"] = "stdlib"
                imported["evidence_status"] = "verified"
            elif module.startswith("."):
                imported["kind"] = "unresolved"
                imported["evidence_status"] = "verified"
                unresolved.append({
                    "file": item["path"], "module": module, "line": imported.get("line"),
                    "evidence_status": "verified", "kind": "unresolved_internal_import",
                })
            else:
                imported["kind"] = "external"
                imported["evidence_status"] = "verified"
                record = external[top]
                record["name"] = top
                record["files"].add(item["path"])
                record["declared"] = top.lower().replace("_", "-") in {name.lower().replace("_", "-") for name in declared} or top in declared
    cycles = []
    try:
        for cycle in nx.simple_cycles(graph):
            if len(cycle) > 1:
                cycles.append(cycle + [cycle[0]])
            if len(cycles) >= 20:
                break
    except Exception:
        cycles = []
    centrality = nx.degree_centrality(graph) if graph.number_of_nodes() else {}
    central = [
        {"file": node, "centrality": round(score, 4), "evidence_status": "verified"}
        for node, score in sorted(centrality.items(), key=lambda item: item[1], reverse=True)[:12]
        if score > 0
    ]
    modules, module_edges = _modules(edges)
    external_list = []
    for record in external.values():
        external_list.append({
            "name": record["name"],
            "files": sorted(record["files"])[:20],
            "file_count": len(record["files"]),
            "declared_in_manifest": bool(record.get("declared")),
            "evidence_status": "verified",
        })
    external_list.sort(key=lambda item: (-item["file_count"], item["name"]))
    file_view = _view(graph, edges, limit=80)
    return {
        "internal_edges": edges[:5000],
        "truncated": len(edges) > 5000,
        "external": external_list,
        "cycles": cycles,
        "central": central,
        "unresolved_imports": unresolved,
        "file_graph": file_view,
        "module_graph": {"nodes": modules, "edges": module_edges},
        "module_stats": [
            {"module": item["label"], "files": item.get("file_count", 1), "evidence_status": "verified"}
            for item in modules
        ],
    }


def _pkg(name: str) -> str:
    return name.split("==")[0].split(">=")[0].strip()


def _modules(edges: list[dict]) -> tuple[list[dict], list[dict]]:
    incoming = defaultdict(int)

    def module_of(path: str) -> str:
        parts = path.split("/")
        if len(parts) == 1:
            return "(root)"
        if parts[0] in {"src", "server", "client", "app"} and len(parts) > 2:
            return "/".join(parts[:2])
        return parts[0]

    nodes = {}
    aggregated = defaultdict(int)
    for edge in edges:
        source = module_of(edge["source"])
        target = module_of(edge["target"])
        nodes.setdefault(source, {"id": f"module:{source}", "label": source, "type": "module", "file_count": 0})
        nodes.setdefault(target, {"id": f"module:{target}", "label": target, "type": "module", "file_count": 0})
        if source != target:
            aggregated[(source, target)] += 1
            incoming[source] += 1
            incoming[target] += 1
    files = defaultdict(set)
    for edge in edges:
        files[module_of(edge["source"])].add(edge["source"])
        files[module_of(edge["target"])].add(edge["target"])
    for name, node in nodes.items():
        node["file_count"] = len(files[name])
        node["degree"] = incoming[name]
    ordered = sorted(nodes.values(), key=lambda item: item["degree"], reverse=True)[:40]
    allowed = {item["label"] for item in ordered}
    module_edges = [
        {
            "id": f"{source}->{target}",
            "source": f"module:{source}",
            "target": f"module:{target}",
            "label": f"{count} imports",
            "evidence_status": "verified",
        }
        for (source, target), count in aggregated.items()
        if source in allowed and target in allowed
    ]
    return ordered, module_edges


def _view(graph: nx.DiGraph, edges: list[dict], limit: int) -> dict:
    degree = dict(graph.degree())
    chosen = [node for node, _degree in sorted(degree.items(), key=lambda item: item[1], reverse=True)[:limit]]
    chosen_set = set(chosen)
    return {
        "nodes": [
            {"id": node, "label": node.split("/")[-1], "type": "file", "file": node, "degree": degree.get(node, 0)}
            for node in chosen
        ],
        "edges": [
            {
                "id": f"{edge['source']}->{edge['target']}:{edge.get('line')}",
                "source": edge["source"], "target": edge["target"], "label": "import",
                "evidence_status": "verified",
            }
            for edge in edges
            if edge["source"] in chosen_set and edge["target"] in chosen_set
        ],
        "truncated": graph.number_of_nodes() > limit,
        "total_nodes": graph.number_of_nodes(),
    }
