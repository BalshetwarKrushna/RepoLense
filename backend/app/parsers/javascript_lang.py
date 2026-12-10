"""JavaScript and TypeScript extraction.

Tree-sitter is used when a grammar imports successfully. Route, import, schema,
and call extraction use structural scans so analysis still works without it.
"""

from __future__ import annotations

import re

from app.utils.parsing import line_of, match_brace

ROUTE_RE = re.compile(
    r"""(?P<obj>[A-Za-z_$][\w$]*)\s*\.\s*(?P<method>get|post|put|patch|delete)\s*\(\s*(?P<q>['"`])(?P<path>[^'"`]*)(?P=q)""",
    re.IGNORECASE,
)
MOUNT_RE = re.compile(
    r"""(?P<obj>[A-Za-z_$][\w$]*)\s*\.\s*use\s*\(\s*(?P<q>['"`])(?P<path>[^'"`]*)(?P=q)\s*,\s*(?P<target>[A-Za-z_$][\w$]*)"""
)
REQUIRE_RE = re.compile(
    r"""(?:const|let|var)\s+(?:\{\s*(?P<names>[^}]+)\s*\}|(?P<name>[A-Za-z_$][\w$]*))\s*=\s*require\(\s*['"](?P<spec>[^'"]+)['"]\s*\)"""
)
IMPORT_RE = re.compile(
    r"""import\s+(?:(?P<default>[A-Za-z_$][\w$]*)\s*,\s*)?(?:\{\s*(?P<names>[^}]+)\s*\}\s*)?from\s*['"](?P<spec>[^'"]+)['"]"""
)
IMPORT_DEFAULT_RE = re.compile(
    r"""import\s+(?P<default>[A-Za-z_$][\w$]*)\s+from\s*['"](?P<spec>[^'"]+)['"]"""
)
FUNC_RE = re.compile(r"""(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)\s*\{""")
ARROW_RE = re.compile(
    r"""(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?(?:\(([^)]*)\)|([A-Za-z_$][\w$]*))\s*=>\s*\{"""
)
CLASS_RE = re.compile(r"""class\s+([A-Za-z_$][\w$]*)""")
APP_RE = re.compile(r"""(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*express\s*\(""")
ROUTER_RE = re.compile(r"""(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:express\.Router|new\s+express\.Router|Router)\s*\(""")
AXIOS_CLIENT_RE = re.compile(
    r"""(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*axios\.create\(\s*\{(?P<body>[\s\S]*?)\}\s*\)"""
)
CALL_RE = re.compile(
    r"""(?P<client>axios|[A-Za-z_$][\w$]*)\s*\.\s*(?P<method>get|post|put|patch|delete)\s*\(\s*(?P<q>['"`])(?P<url>[^'"`]*)(?P=q)(?P<rest>[^;\n]{0,240})"""
)
FETCH_RE = re.compile(
    r"""fetch\(\s*(?P<q>['"`])(?P<url>[^'"`]*)(?P=q)(?P<rest>[^;\n]{0,240})"""
)
CONST_RE = re.compile(r"""(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*['"]([^'"]+)['"]""")
ENV_RE = re.compile(r"""process\.env(?:\.([A-Za-z_][\w]*)|\[\s*['"]([^'"]+)['"]\s*\])""")
MONGOOSE_MODEL_RE = re.compile(r"""mongoose\.model\(\s*['"]([^'"]+)['"]""")
SCHEMA_RE = re.compile(r"""new\s+(?:mongoose\.)?Schema\(\s*\{""")
CALL_NAME_RE = re.compile(r"""(?<![.\w$])([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*\(""")
IGNORED_CALLS = {
    "if", "for", "while", "switch", "catch", "function", "return", "require", "import",
    "console.log", "console.error", "console.warn", "JSON.parse", "JSON.stringify",
    "Object.keys", "Object.values", "parseInt", "parseFloat", "Boolean", "String", "Number",
    "res.json", "res.send", "res.status", "next", "super",
}


def parse_javascript(path: str, source: str) -> dict:
    language = "typescript" if path.endswith((".ts", ".tsx")) else "javascript"
    constants = {match.group(1): match.group(2) for match in CONST_RE.finditer(source)}
    imports = _imports(source)
    routers = [{"name": match.group(1), "line": line_of(source, match.start()), "kind": "express_router"} for match in ROUTER_RE.finditer(source)]
    apps = [{"name": match.group(1), "line": line_of(source, match.start()), "kind": "express"} for match in APP_RE.finditer(source)]
    functions = _functions(source)
    tree_notes = _tree_sitter_symbols(source, language)
    if tree_notes:
        known = {item["name"] for item in functions}
        for item in tree_notes:
            if item["name"] not in known:
                functions.append(item)
    endpoints = _routes(source, functions)
    entities = _mongoose(source)
    hints = []
    modules = {item["module"] for item in imports}
    if "express" in modules or apps or routers or endpoints:
        hints.append("express")
    if "mongoose" in modules or entities:
        hints.append("mongoose")
    if "react" in modules or path.endswith((".jsx", ".tsx")):
        hints.append("react")
    if any(item["module"] == "axios" or item["module"].startswith("axios/") for item in imports) or "axios." in source:
        hints.append("axios")
    return {
        "path": path,
        "language": language,
        "semantic": True,
        "parse_error": None,
        "lines": source.count("\n") + 1,
        "nonblank": len([line for line in source.splitlines() if line.strip()]),
        "docstring": "",
        "imports": imports,
        "symbols": [_symbol_from_function(item) for item in functions] + [
            {"name": item["name"], "kind": "class", "start_line": item["line"], "end_line": item["line"], "complexity": None, "calls": [], "params": []}
            for item in ({"name": match.group(1), "line": line_of(source, match.start())} for match in CLASS_RE.finditer(source))
        ],
        "routers": routers,
        "apps": apps,
        "endpoints": endpoints,
        "includes": _mounts(source),
        "entities": entities,
        "schemas": [],
        "hints": hints,
        "env_vars": [
            {"name": match.group(1) or match.group(2), "line": line_of(source, match.start()), "status": "verified"}
            for match in ENV_RE.finditer(source)
        ],
        "frontend_calls": _frontend_calls(source, constants),
        "functions": functions,
        "extraction_method": "javascript_scan",
        "tree_sitter": bool(tree_notes),
    }


def _symbol_from_function(item: dict) -> dict:
    return {
        "name": item["name"],
        "kind": "function",
        "start_line": item["start_line"],
        "end_line": item["end_line"],
        "complexity": item.get("complexity"),
        "calls": item.get("calls", []),
        "params": item.get("params", []),
    }


def _imports(source: str) -> list[dict]:
    imports = []
    for match in REQUIRE_RE.finditer(source):
        line = line_of(source, match.start())
        spec = match.group("spec")
        if match.group("name"):
            imports.append({"module": spec, "symbol": None, "local": match.group("name"), "level": 0, "line": line, "names": []})
        else:
            names = [part.strip().split(" as ")[-1].strip().split(":")[-1].strip() for part in match.group("names").split(",") if part.strip()]
            for name in names:
                original = name
                imports.append({"module": spec, "symbol": original, "local": name, "level": 0, "line": line, "names": names})
    for match in IMPORT_DEFAULT_RE.finditer(source):
        imports.append({
            "module": match.group("spec"), "symbol": None, "local": match.group("default"),
            "level": 0, "line": line_of(source, match.start()), "names": [],
        })
    for match in IMPORT_RE.finditer(source):
        line = line_of(source, match.start())
        spec = match.group("spec")
        if match.group("default"):
            imports.append({
                "module": spec, "symbol": None, "local": match.group("default"),
                "level": 0, "line": line, "names": [],
            })
        if match.group("names"):
            names = [part.strip().split(" as ")[-1].strip() for part in match.group("names").split(",") if part.strip()]
            for part in match.group("names").split(","):
                part = part.strip()
                if not part:
                    continue
                if " as " in part:
                    orig, local = [p.strip() for p in part.split(" as ", 1)]
                else:
                    orig = local = part
                imports.append({
                    "module": spec, "symbol": orig, "local": local,
                    "level": 0, "line": line, "names": names,
                })
    return imports


def _functions(source: str) -> list[dict]:
    functions = []
    for regex in (FUNC_RE, ARROW_RE):
        for match in regex.finditer(source):
            if regex is FUNC_RE:
                params_raw = match.group(2) or ""
            else:
                params_raw = match.group(2) or match.group(3) or ""
            open_index = source.find("{", match.end() - 1)
            end = match_brace(source, open_index) if open_index >= 0 else match.end()
            body = source[open_index:end + 1] if open_index >= 0 else ""
            calls = _calls_in(body, line_of(source, open_index if open_index >= 0 else match.start()))
            functions.append({
                "name": match.group(1),
                "start_line": line_of(source, match.start()),
                "end_line": line_of(source, end),
                "params": [part.strip().split("=")[0].strip() for part in params_raw.split(",") if part.strip()],
                "calls": calls,
                "complexity": _rough_complexity(body),
            })
    return functions


def _calls_in(body: str, start_line: int) -> list[dict]:
    calls = []
    for match in CALL_NAME_RE.finditer(body):
        name = match.group(1)
        if name in IGNORED_CALLS or name.split(".")[-1] in {"log", "json", "send", "status"}:
            continue
        line = start_line + body.count("\n", 0, match.start()) - 1
        short = name.split(".")[-1]
        db = short in {"find", "findOne", "findById", "create", "save", "updateOne", "deleteOne", "insertMany", "query", "execute"}
        target = name.split(".")[0] if db and "." in name else None
        calls.append({"name": name, "line": max(line, 1), "db": db, "target": target})
    return calls


def _rough_complexity(body: str) -> int:
    tokens = len(re.findall(r"\b(if|for|while|case|catch)\b|\?|&&|\|\|", body))
    return 1 + tokens


def _routes(source: str, functions: list[dict]) -> list[dict]:
    routes = []
    for match in ROUTE_RE.finditer(source):
        line = line_of(source, match.start())
        window = source[match.end(): source.find("\n", match.end()) if source.find("\n", match.end()) != -1 else len(source)]
        # Include a little more than one line when the handler starts immediately.
        extra_end = min(len(source), match.end() + 300)
        window = source[match.end(): extra_end]
        head = window.split("{")[0]
        idents = [
            ident for ident in re.findall(r"[A-Za-z_$][\w$]*", head)
            if ident not in {"async", "function", "req", "res", "next", match.group("obj")}
        ]
        if "=>" in head or "function" in head:
            middleware = idents
            handler = None
        else:
            handler = idents[-1] if idents else None
            middleware = idents[:-1]
        named = next((item for item in functions if item["start_line"] == line), None)
        body_start = source.find("{", match.end())
        calls = []
        end_line = line
        if body_start != -1 and body_start - match.end() < 250:
            end = match_brace(source, body_start)
            calls = _calls_in(source[body_start:end + 1], line_of(source, body_start))
            end_line = line_of(source, end)
        if named:
            calls = named["calls"]
            handler = named["name"]
            end_line = named["end_line"]
        auth = []
        for name in middleware:
            auth.append({
                "name": name,
                "evidence_status": "inferred" if any(token in name.lower() for token in ("auth", "jwt", "guard")) else "verified",
                "role": "auth" if any(token in name.lower() for token in ("auth", "jwt", "guard")) else "middleware",
            })
        routes.append({
            "router_name": match.group("obj"),
            "methods": [match.group("method").upper()],
            "method_status": "verified",
            "raw_path": match.group("path"),
            "path": match.group("path") if match.group("path").startswith("/") else f"/{match.group('path')}",
            "handler": handler or f"{match.group('method').lower()}_{match.group('path').strip('/') or 'root'}",
            "start_line": line,
            "end_line": end_line,
            "params": [{"name": name, "annotation": None, "kind": "path", "evidence_status": "verified"} for name in re.findall(r":([A-Za-z_][\w]*)", match.group("path"))],
            "response_model": None,
            "status_code": None,
            "status_code_status": "unknown",
            "auth": auth,
            "calls": calls,
            "evidence_status": "verified",
            "extraction_method": "express_route_scan",
        })
    return routes


def _mounts(source: str) -> list[dict]:
    mounts = []
    for match in MOUNT_RE.finditer(source):
        mounts.append({
            "parent": match.group("obj"),
            "target": match.group("target"),
            "prefix": match.group("path"),
            "line": line_of(source, match.start()),
            "kind": "express",
        })
    return mounts


def _mongoose(source: str) -> list[dict]:
    entities = []
    for match in SCHEMA_RE.finditer(source):
        open_index = source.find("{", match.start())
        end = match_brace(source, open_index)
        body = source[open_index + 1:end]
        fields = _schema_fields(body)
        model_match = MONGOOSE_MODEL_RE.search(source[end:end + 300])
        name = model_match.group(1) if model_match else "Schema"
        entities.append({
            "name": name,
            "class_name": name,
            "kind": "collection",
            "technology": "mongoose",
            "start_line": line_of(source, match.start()),
            "end_line": line_of(source, end),
            "fields": fields,
            "relationships": [
                {
                    "source": name,
                    "attribute": field["name"],
                    "target": field["ref"],
                    "kind": "objectid_ref",
                    "explicit": True,
                    "evidence_status": "verified",
                }
                for field in fields if field.get("ref")
            ],
            "evidence_status": "verified",
            "extraction_method": "mongoose_schema_scan",
        })
    return entities


def _schema_fields(body: str) -> list[dict]:
    fields = []
    depth = 0
    current = []
    parts = []
    for char in body:
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current))
    for part in parts:
        if ":" not in part:
            continue
        name, rest = part.split(":", 1)
        name = name.strip().strip("'\"")
        if not re.match(r"^[A-Za-z_][\w]*$", name):
            continue
        ref_match = re.search(r"""ref\s*:\s*['"]([^'"]+)['"]""", rest)
        type_match = re.search(r"""type\s*:\s*([A-Za-z_][\w.]*)""", rest)
        shorthand = re.match(r"\s*([A-Za-z_][\w.]*)\s*$", rest)
        data_type = type_match.group(1) if type_match else (shorthand.group(1) if shorthand else "unknown")
        required = bool(re.search(r"required\s*:\s*true", rest))
        unique = bool(re.search(r"unique\s*:\s*true", rest))
        default_match = re.search(r"""default\s*:\s*['"]?([^,}'"]+)""", rest)
        fields.append({
            "name": name,
            "data_type": data_type.split(".")[-1],
            "primary_key": name == "_id" or name == "id",
            "nullable": not required,
            "unique": unique,
            "default": default_match.group(1).strip() if default_match else None,
            "foreign_key": ref_match.group(1) if ref_match else None,
            "ref": ref_match.group(1) if ref_match else None,
            "required": required,
            "evidence_status": "verified",
        })
    return fields


def _frontend_calls(source: str, constants: dict[str, str]) -> list[dict]:
    clients = {"axios": ""}
    for match in AXIOS_CLIENT_RE.finditer(source):
        base = re.search(r"""baseURL\s*:\s*['"]([^'"]+)['"]""", match.group("body"))
        clients[match.group(1)] = base.group(1) if base else ""
    calls = []
    for match in CALL_RE.finditer(source):
        client = match.group("client")
        if client not in clients and client != "axios":
            continue
        url = _substitute(match.group("url"), constants)
        base = clients.get(client, "")
        path, status = _join_base(base, url)
        body = _body_fields(match.group("rest"))
        calls.append({
            "client": client,
            "method": match.group("method").upper(),
            "raw_url": match.group("url"),
            "path": path,
            "line": line_of(source, match.start()),
            "body_fields": body,
            "evidence_status": status,
            "extraction_method": "axios_or_client_scan",
        })
    for match in FETCH_RE.finditer(source):
        url = _substitute(match.group("url"), constants)
        method_match = re.search(r"""method\s*:\s*['"]([A-Za-z]+)['"]""", match.group("rest") or "")
        path, status = _join_base("", url)
        calls.append({
            "client": "fetch",
            "method": method_match.group(1).upper() if method_match else "GET",
            "raw_url": match.group("url"),
            "path": path,
            "line": line_of(source, match.start()),
            "body_fields": [],
            "evidence_status": "inferred" if method_match is None else status,
            "extraction_method": "fetch_scan",
        })
    return calls


def _substitute(url: str, constants: dict[str, str]) -> str:
    def repl(match: re.Match) -> str:
        name = match.group(1)
        if name in constants:
            return constants[name]
        return "{" + name + "}"
    return re.sub(r"\$\{([A-Za-z_$][\w$]*)\}", repl, url)


def _join_base(base: str, url: str) -> tuple[str, str]:
    from urllib.parse import urlparse

    status = "inferred" if "{" in url else "verified"
    if url.startswith("http://") or url.startswith("https://"):
        return urlparse(url).path or "/", status
    if base.startswith("http://") or base.startswith("https://"):
        base_path = urlparse(base).path
    else:
        base_path = base
    if not base_path:
        return url if url.startswith("/") else f"/{url}", status
    left = base_path.rstrip("/")
    right = url if url.startswith("/") else f"/{url}"
    return f"{left}{right}", status


def _body_fields(rest: str) -> list[dict]:
    match = re.search(r"\{\s*([^}]{0,200})\}", rest or "")
    if not match:
        return []
    fields = []
    for part in match.group(1).split(","):
        text = part.strip()
        if not text:
            continue
        name = text.split(":")[0].strip()
        if re.match(r"^[A-Za-z_$][\w$]*$", name):
            fields.append({"name": name, "data_type": "unknown", "evidence_status": "verified"})
    return fields


def _tree_sitter_symbols(source: str, language: str) -> list[dict]:
    if language == "typescript":
        return []
    try:
        import tree_sitter_javascript as tsjavascript
        from tree_sitter import Language, Parser
    except Exception:
        return []
    try:
        parser = Parser(Language(tsjavascript.language()))
        tree = parser.parse(source.encode("utf-8"))
    except Exception:
        return []
    symbols = []

    def walk(node) -> None:
        if node.type in {"function_declaration", "class_declaration"}:
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                symbols.append({
                    "name": source[name_node.start_byte:name_node.end_byte],
                    "start_line": node.start_point[0] + 1,
                    "end_line": node.end_point[0] + 1,
                    "params": [],
                    "calls": [],
                    "complexity": None,
                })
        for child in node.children:
            walk(child)

    walk(tree.root_node)
    return symbols
