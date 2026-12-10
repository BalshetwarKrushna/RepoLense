"""Python static extraction using the standard library AST."""

from __future__ import annotations

import ast

from app.utils.parsing import (
    SIMPLE_TYPES,
    annotation_base,
    call_name,
    complexity_of,
    direct_calls,
    expr_name,
    join_route,
    literal,
    normalize_flask_path,
    path_params,
)

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head", "trace"}
DB_SUFFIXES = {"query", "filter", "filter_by", "add", "commit", "execute", "delete", "get", "save", "refresh", "flush", "all", "first", "scalar"}


def parse_python(path: str, source: str) -> dict:
    result = _empty(path, source)
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        result["parse_error"] = f"Python syntax error: {exc.msg} (line {exc.lineno})"
        return result
    result["docstring"] = ast.get_docstring(tree) or ""
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            _imports(node, result)
        elif isinstance(node, ast.Assign):
            _assign(node, result)
        elif isinstance(node, ast.AnnAssign):
            pass
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _function(node, result, prefix="")
        elif isinstance(node, ast.ClassDef):
            _class(node, result)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            _expr_call(node.value, result)
    if any(item in result["hints"] for item in ("fastapi", "flask", "django")):
        result["hints"].append("python-web")
    return result


def _empty(path: str, source: str) -> dict:
    return {
        "path": path,
        "language": "python",
        "semantic": True,
        "parse_error": None,
        "lines": source.count("\n") + (0 if not source else 1 if source.endswith("\n") else 1),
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
        "env_vars": _env_vars(source),
        "frontend_calls": [],
        "extraction_method": "python_ast",
    }


def _env_vars(source: str) -> list[dict]:
    import re
    found = []
    for match in re.finditer(r"""os\.(?:getenv|environ\.get)\(\s*['\"]([^'\"]+)['\"]""", source):
        found.append({"name": match.group(1), "line": source.count("\n", 0, match.start()) + 1, "status": "verified"})
    for match in re.finditer(r"""os\.environ\[\s*['\"]([^'\"]+)['\"]\s*\]""", source):
        found.append({"name": match.group(1), "line": source.count("\n", 0, match.start()) + 1, "status": "verified"})
    return found


def _imports(node: ast.AST, result: dict) -> None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            local = alias.asname or alias.name.split(".")[0]
            result["imports"].append({
                "module": alias.name, "symbol": None, "local": local, "level": 0, "line": node.lineno,
            })
            _hint_module(alias.name, result)
    elif isinstance(node, ast.ImportFrom):
        module = node.module or ""
        for alias in node.names:
            local = alias.asname or alias.name
            result["imports"].append({
                "module": module, "symbol": alias.name, "local": local, "level": node.level or 0, "line": node.lineno,
            })
            _hint_module(module, result)


def _hint_module(module: str, result: dict) -> None:
    root = (module or "").split(".")[0]
    mapping = {
        "fastapi": "fastapi", "flask": "flask", "django": "django", "sqlalchemy": "sqlalchemy",
        "pydantic": "pydantic", "rest_framework": "django",
    }
    if root in mapping and mapping[root] not in result["hints"]:
        result["hints"].append(mapping[root])


def _assign(node: ast.Assign, result: dict) -> None:
    if not isinstance(node.value, ast.Call) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
        if _is_urlpatterns(node):
            _urlpatterns(node, result)
        return
    name = node.targets[0].id
    call = node.value
    called = call_name(call) or ""
    short = called.split(".")[-1]
    if short == "APIRouter":
        result["routers"].append({"name": name, "prefix": _kw(call, "prefix") or "", "line": node.lineno, "kind": "fastapi"})
    elif short == "FastAPI":
        result["apps"].append({"name": name, "line": node.lineno, "kind": "fastapi"})
        result["hints"].append("fastapi")
    elif short == "Flask":
        result["apps"].append({"name": name, "line": node.lineno, "kind": "flask"})
        result["hints"].append("flask")
    elif short == "Blueprint":
        result["routers"].append({
            "name": name, "prefix": _kw(call, "url_prefix") or "", "line": node.lineno, "kind": "flask",
        })
        result["hints"].append("flask")
    elif short == "include_router":
        pass
    if short == "include_router" or (isinstance(call.func, ast.Attribute) and call.func.attr == "include_router"):
        _include(call, name if short != "include_router" else "", result, "fastapi")
    if isinstance(call.func, ast.Attribute) and call.func.attr == "register_blueprint":
        _include(call, expr_name(call.func.value) or "", result, "flask")
    if _is_urlpatterns(node):
        _urlpatterns(node, result)


def _is_urlpatterns(node: ast.Assign) -> bool:
    return any(isinstance(target, ast.Name) and target.id == "urlpatterns" for target in node.targets)


def _include(call: ast.Call, parent: str, result: dict, kind: str) -> None:
    if not call.args or not isinstance(call.args[0], ast.Name):
        return
    prefix_key = "prefix" if kind == "fastapi" else "url_prefix"
    result["includes"].append({
        "parent": parent or (expr_name(call.func.value) if isinstance(call.func, ast.Attribute) else ""),
        "target": call.args[0].id,
        "prefix": _kw(call, prefix_key) or "",
        "line": call.lineno,
        "kind": kind,
    })


def _function(node: ast.FunctionDef | ast.AsyncFunctionDef, result: dict, prefix: str) -> None:
    name = f"{prefix}.{node.name}" if prefix else node.name
    calls = []
    for call in direct_calls(node):
        cname = call_name(call)
        if not cname:
            continue
        calls.append({"name": cname, "line": call.lineno, "db": _db_call(call, cname), "target": _db_target(call, cname)})
    symbol = {
        "name": name,
        "kind": "function",
        "start_line": node.lineno,
        "end_line": getattr(node, "end_lineno", node.lineno),
        "complexity": complexity_of(node),
        "calls": calls,
        "params": [arg.arg for arg in node.args.args],
    }
    result["symbols"].append(symbol)
    for decorator in node.decorator_list:
        endpoint = _route_decorator(decorator, node, result)
        if endpoint:
            result["endpoints"].append(endpoint)


def _class(node: ast.ClassDef, result: dict) -> None:
    bases = [expr_name(base) or "" for base in node.bases]
    result["symbols"].append({
        "name": node.name,
        "kind": "class",
        "start_line": node.lineno,
        "end_line": getattr(node, "end_lineno", node.lineno),
        "complexity": None,
        "bases": bases,
        "calls": [],
        "params": [],
    })
    if any(base.endswith("BaseModel") for base in bases):
        result["schemas"].append(_pydantic(node))
        result["hints"].append("pydantic")
    entity = _entity(node, bases)
    if entity:
        result["entities"].append(entity)
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _function(child, result, node.name)


def _pydantic(node: ast.ClassDef) -> dict:
    fields = []
    for child in node.body:
        if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
            fields.append({
                "name": child.target.id,
                "data_type": expr_name(child.annotation) or "unknown",
                "required": child.value is None,
                "default": _safe_default(child.value),
                "evidence_status": "verified",
            })
    return {
        "name": node.name,
        "fields": fields,
        "start_line": node.lineno,
        "end_line": getattr(node, "end_lineno", node.lineno),
        "evidence_status": "verified",
    }


def _entity(node: ast.ClassDef, bases: list[str]) -> dict | None:
    tablename = None
    fields = []
    relationships = []
    django = any(base.endswith("models.Model") or base == "Model" for base in bases)
    sqlalchemy = any(base.endswith("Base") or base.endswith("DeclarativeBase") for base in bases)
    for child in node.body:
        if isinstance(child, ast.Assign) and len(child.targets) == 1 and isinstance(child.targets[0], ast.Name):
            if child.targets[0].id == "__tablename__" and isinstance(child.value, ast.Constant):
                tablename = str(child.value.value)
                sqlalchemy = True
            elif isinstance(child.value, ast.Call):
                column = _column(child.targets[0].id, child.value)
                if column:
                    sqlalchemy = True
                    fields.append(column)
                relation = _relationship(child.targets[0].id, child.value, tablename or node.name.lower())
                if relation:
                    sqlalchemy = True
                    relationships.append(relation)
                django_field = _django_field(child.targets[0].id, child.value)
                if django_field and django:
                    fields.append(django_field["field"])
                    if django_field.get("relationship"):
                        relationships.append(django_field["relationship"])
        elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name) and isinstance(child.value, ast.Call):
            column = _column(child.target.id, child.value)
            if column:
                sqlalchemy = True
                fields.append(column)
    if not sqlalchemy and not django:
        return None
    technology = "django" if django and not sqlalchemy else "sqlalchemy"
    return {
        "name": tablename or node.name.lower(),
        "class_name": node.name,
        "kind": "table",
        "technology": technology,
        "file": "",
        "start_line": node.lineno,
        "end_line": getattr(node, "end_lineno", node.lineno),
        "fields": fields,
        "relationships": relationships,
        "evidence_status": "verified",
        "extraction_method": "python_ast",
    }


def _column(name: str, call: ast.Call) -> dict | None:
    called = call_name(call) or ""
    short = called.split(".")[-1]
    if short not in {"Column", "mapped_column"}:
        return None
    data_type = "unknown"
    foreign = None
    for arg in call.args:
        if isinstance(arg, ast.Name):
            data_type = arg.id
        elif isinstance(arg, ast.Attribute):
            data_type = arg.attr
        elif isinstance(arg, ast.Call) and (call_name(arg) or "").split(".")[-1] == "ForeignKey":
            foreign = _foreign_key(arg)
    primary = bool(_kw_raw(call, "primary_key"))
    nullable = _kw_raw(call, "nullable")
    unique = bool(_kw_raw(call, "unique"))
    default = _kw(call, "default")
    required = False if nullable is True else True if nullable is False or primary else True
    return {
        "name": name,
        "data_type": data_type,
        "primary_key": primary,
        "nullable": False if primary else (True if nullable is None else bool(nullable)),
        "unique": unique or primary,
        "default": default,
        "foreign_key": foreign,
        "required": required,
        "evidence_status": "verified",
    }


def _foreign_key(call: ast.Call) -> str | None:
    if call.args and isinstance(call.args[0], ast.Constant):
        return str(call.args[0].value)
    return None


def _relationship(name: str, call: ast.Call, source: str) -> dict | None:
    if (call_name(call) or "").split(".")[-1] != "relationship":
        return None
    target = call.args[0].value if call.args and isinstance(call.args[0], ast.Constant) else None
    return {
        "source": source,
        "attribute": name,
        "target": target,
        "kind": "orm_relationship",
        "explicit": True,
        "evidence_status": "verified",
    }


def _django_field(name: str, call: ast.Call) -> dict | None:
    called = call_name(call) or ""
    if "models." not in called and not called.endswith("Field"):
        return None
    short = called.split(".")[-1]
    if short == "ForeignKey":
        target = None
        if call.args and isinstance(call.args[0], ast.Constant):
            target = str(call.args[0].value)
        elif call.args and isinstance(call.args[0], ast.Name):
            target = call.args[0].id
        return {
            "field": {
                "name": name, "data_type": "ForeignKey", "primary_key": False, "nullable": not bool(_kw_raw(call, "null") is False),
                "unique": bool(_kw_raw(call, "unique")), "default": _kw(call, "default"), "foreign_key": target,
                "required": _kw_raw(call, "null") is not True, "evidence_status": "verified",
            },
            "relationship": {
                "source": "", "attribute": name, "target": target, "kind": "foreign_key",
                "explicit": True, "evidence_status": "verified",
            },
        }
    if not short.endswith("Field"):
        return None
    return {
        "field": {
            "name": name, "data_type": short, "primary_key": short == "AutoField" or bool(_kw_raw(call, "primary_key")),
            "nullable": bool(_kw_raw(call, "null")), "unique": bool(_kw_raw(call, "unique")),
            "default": _kw(call, "default"), "foreign_key": None,
            "required": not bool(_kw_raw(call, "null") or _kw_raw(call, "blank")),
            "evidence_status": "verified",
        }
    }


def _route_decorator(decorator: ast.AST, func: ast.AST, result: dict) -> dict | None:
    if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
        return None
    method = decorator.func.attr.lower()
    router_name = decorator.func.value.id if isinstance(decorator.func.value, ast.Name) else None
    if router_name is None:
        return None
    if method not in HTTP_METHODS and method != "route":
        return None
    raw_path = decorator.args[0].value if decorator.args and isinstance(decorator.args[0], ast.Constant) and isinstance(decorator.args[0].value, str) else None
    if raw_path is None:
        return None
    methods = [method.upper()] if method in HTTP_METHODS else []
    method_status = "verified"
    if method == "route":
        declared = _kw_raw(decorator, "methods")
        if isinstance(declared, list) and declared:
            methods = [str(item).upper() for item in declared]
        else:
            methods = ["GET"]
            method_status = "inferred"
    path = normalize_flask_path(raw_path)
    params = _params(func, path)
    status_code = _kw_raw(decorator, "status_code")
    response_model = _kw(decorator, "response_model")
    auth = _auth(decorator, func)
    calls = next((item["calls"] for item in result["symbols"] if item["name"] == func.name), [])
    return {
        "router_name": router_name,
        "methods": methods,
        "method_status": method_status,
        "raw_path": raw_path,
        "path": path,
        "handler": func.name,
        "start_line": decorator.lineno,
        "end_line": getattr(func, "end_lineno", func.lineno),
        "params": params,
        "response_model": response_model,
        "status_code": status_code if isinstance(status_code, int) else None,
        "status_code_status": "verified" if isinstance(status_code, int) else "inferred",
        "auth": auth,
        "calls": calls,
        "evidence_status": "verified",
        "extraction_method": "python_ast_decorator",
    }


def _params(func: ast.AST, path: str) -> list[dict]:
    names = set(path_params(path))
    params = []
    for arg in list(func.args.args) + list(func.args.kwonlyargs):
        if arg.arg in {"self", "cls"}:
            continue
        annotation = expr_name(arg.annotation)
        default = _has_default(func, arg.arg)
        depends = _depends_name(func, arg.arg)
        if depends:
            params.append({"name": arg.arg, "annotation": annotation, "kind": "depends", "depends": depends, "evidence_status": "verified"})
            continue
        if arg.arg in names:
            params.append({"name": arg.arg, "annotation": annotation_base(annotation), "kind": "path", "evidence_status": "verified"})
            continue
        params.append({"name": arg.arg, "annotation": annotation_base(annotation), "kind": "candidate", "default": default, "evidence_status": "verified"})
    return params


def _has_default(func: ast.AST, name: str) -> bool:
    args = list(func.args.args)
    defaults = list(func.args.defaults)
    positional = args[-len(defaults):] if defaults else []
    if any(arg.arg == name for arg in positional):
        return True
    return any(arg.arg == name for arg in func.args.kwonlyargs)


def _depends_name(func: ast.AST, name: str) -> str | None:
    all_args = list(func.args.args) + list(func.args.kwonlyargs)
    defaults = list(func.args.defaults)
    mapping: dict[str, ast.AST] = {}
    if defaults:
        for arg, default in zip(all_args[-len(defaults):], defaults):
            mapping[arg.arg] = default
    for arg, default in zip(func.args.kwonlyargs, func.args.kw_defaults):
        if default is not None:
            mapping[arg.arg] = default
    default = mapping.get(name)
    if isinstance(default, ast.Call) and (call_name(default) or "").split(".")[-1] == "Depends":
        if default.args:
            return expr_name(default.args[0])
    return None


def _auth(decorator: ast.Call, func: ast.AST) -> list[dict]:
    found = []
    for param in _params(func, ""):
        if param["kind"] == "depends":
            dep = param.get("depends") or param["name"]
            status = "inferred" if _looks_like_auth(dep) else "verified"
            found.append({"name": dep, "evidence_status": status, "role": "auth" if _looks_like_auth(dep) else "dependency"})
    value = _kw_node(decorator, "dependencies")
    if isinstance(value, (ast.List, ast.Tuple)):
        for item in value.elts:
            if isinstance(item, ast.Call) and item.args:
                dep = expr_name(item.args[0]) or "dependency"
                found.append({
                    "name": dep,
                    "evidence_status": "inferred" if _looks_like_auth(dep) else "verified",
                    "role": "auth" if _looks_like_auth(dep) else "dependency",
                })
    return found


def _looks_like_auth(name: str) -> bool:
    lower = name.lower()
    return any(token in lower for token in ("auth", "current_user", "login", "jwt", "permission", "require_user"))


def _db_call(call: ast.Call, name: str) -> bool:
    short = name.split(".")[-1]
    return short in DB_SUFFIXES or "objects" in name.split(".")


def _db_target(call: ast.Call, name: str) -> str | None:
    if call.args and isinstance(call.args[0], ast.Name) and name.endswith(".query"):
        return call.args[0].id
    parts = name.split(".")
    if "objects" in parts:
        return parts[0]
    if parts[0][:1].isupper() and parts[-1] in DB_SUFFIXES:
        return parts[0]
    return None


def _urlpatterns(node: ast.Assign, result: dict) -> None:
    if not isinstance(node.value, (ast.List, ast.Tuple)):
        return
    result["hints"].append("django")
    for item in node.value.elts:
        if not isinstance(item, ast.Call):
            continue
        called = (call_name(item) or "").split(".")[-1]
        if called not in {"path", "re_path"} or not item.args:
            continue
        raw = item.args[0].value if isinstance(item.args[0], ast.Constant) else None
        if not isinstance(raw, str):
            continue
        view = expr_name(item.args[1]) if len(item.args) > 1 else None
        path_norm = join_route(normalize_flask_path(raw))
        result["endpoints"].append({
            "router_name": "urlpatterns",
            "methods": ["GET"],
            "method_status": "unknown",
            "raw_path": raw,
            "path": path_norm,
            "handler": (view or "unknown").split(".")[-1],
            "start_line": item.lineno,
            "end_line": item.lineno,
            "params": [{"name": name, "annotation": None, "kind": "path", "evidence_status": "verified"} for name in path_params(path_norm)],
            "response_model": None,
            "status_code": None,
            "status_code_status": "unknown",
            "auth": [],
            "calls": [],
            "evidence_status": "verified",
            "extraction_method": "django_urlpatterns",
            "django_prefix_parent": "urlpatterns",
        })


def _expr_call(call: ast.Call, result: dict) -> None:
    if not isinstance(call.func, ast.Attribute):
        return
    if call.func.attr == "include_router":
        _include(call, expr_name(call.func.value) or "", result, "fastapi")
    elif call.func.attr == "register_blueprint":
        _include(call, expr_name(call.func.value) or "", result, "flask")


def _kw(call: ast.Call, name: str) -> str | None:
    value = _kw_raw(call, name)
    return value if isinstance(value, str) else (expr_name(_kw_node(call, name)) if _kw_node(call, name) else None)


def _kw_raw(call: ast.Call, name: str):
    node = _kw_node(call, name)
    if node is None:
        return None
    return literal(node)


def _kw_node(call: ast.Call, name: str) -> ast.AST | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _safe_default(node: ast.AST | None):
    if node is None:
        return None
    value = literal(node)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return expr_name(node)
