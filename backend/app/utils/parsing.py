"""Shared parsing helpers. Values are read structurally and never executed."""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import PurePosixPath

SIMPLE_TYPES = {
    "int", "str", "float", "bool", "bytes", "None", "Any", "object",
    "dict", "list", "set", "tuple", "Decimal", "datetime", "date",
}
SKIP_ANNOTATIONS = SIMPLE_TYPES | {
    "Session", "Request", "Response", "BackgroundTasks", "UploadFile",
    "HTTPException", "WebSocket", "Query", "Path", "Header", "Cookie", "Body",
    "Depends",
}
STDLIB_TOP = None


def file_hash(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8", errors="replace")).hexdigest()


def literal(node: ast.AST):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.List):
        values = []
        for item in node.elts:
            value = literal(item)
            if value is None and not isinstance(item, ast.Constant):
                return None
            values.append(value)
        return values
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        if isinstance(node.operand.value, (int, float)):
            return -node.operand.value
    return None


def expr_name(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = expr_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Constant):
        return repr(node.value)
    if isinstance(node, ast.Subscript):
        return f"{expr_name(node.value)}[{expr_name(node.slice)}]"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return f"{expr_name(node.left)} | {expr_name(node.right)}"
    if isinstance(node, ast.Tuple):
        return ", ".join(expr_name(item) or "?" for item in node.elts)
    return None


def annotation_base(annotation: str | None) -> str | None:
    if not annotation:
        return None
    text = annotation.split("|")[0].strip()
    if "[" in text:
        inner = text[text.find("[") + 1 : text.rfind("]")]
        text = inner.split(",")[0].strip() or text[: text.find("[")]
    return text.split(".")[-1]


def join_route(*parts: str | None) -> str:
    segments: list[str] = []
    for part in parts:
        if part is None:
            continue
        text = str(part).strip()
        if not text or text == "/":
            continue
        segments.append(text.strip("/"))
    if not segments:
        return "/"
    return "/" + "/".join(segments)


def normalize_flask_path(path: str) -> str:
    return re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"{\1}", path)


def path_params(path: str) -> list[str]:
    return re.findall(r"{([^}]+)}", path)


def norm_join(base_dir: str, spec: str) -> str:
    parts: list[str] = [part for part in PurePosixPath(base_dir).parts if part not in {"", "."}]
    for part in PurePosixPath(spec).parts:
        if part in {"", "."}:
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/".join(parts)


def resolve_python_module(current_file: str, module: str, level: int, paths: set[str]) -> str | None:
    current = PurePosixPath(current_file)
    if level:
        parent_parts = list(current.parent.parts)
        for _ in range(max(level - 1, 0)):
            if parent_parts:
                parent_parts.pop()
        extra = tuple(module.split(".")) if module else ()
        rel = "/".join((*parent_parts, *extra))
    else:
        if not module:
            return None
        rel = module.replace(".", "/")
    candidates = [f"{rel}.py", f"{rel}/__init__.py"]
    for candidate in candidates:
        if candidate in paths:
            return candidate
    matches = [
        path
        for path in paths
        if path.endswith(f"/{rel}.py") or path.endswith(f"/{rel}/__init__.py")
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def resolve_js_spec(current_file: str, spec: str, paths: set[str]) -> str | None:
    if not spec.startswith("."):
        return None
    base = str(PurePosixPath(current_file).parent)
    rel = norm_join(base if base != "." else "", spec)
    suffixes = [
        "",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".mjs",
        ".cjs",
        "/index.js",
        "/index.jsx",
        "/index.ts",
        "/index.tsx",
    ]
    for suffix in suffixes:
        candidate = f"{rel}{suffix}" if rel else suffix.lstrip("/")
        if candidate in paths:
            return candidate
    return None


def stdlib_names() -> set[str]:
    global STDLIB_TOP
    if STDLIB_TOP is None:
        STDLIB_TOP = set(getattr(__import__("sys"), "stdlib_module_names", ()))
        STDLIB_TOP.update({"typing", "dataclasses", "pathlib", "collections", "functools", "itertools"})
    return STDLIB_TOP


def call_name(node: ast.Call) -> str | None:
    return expr_name(node.func)


def direct_calls(function: ast.AST) -> list[ast.Call]:
    found: list[ast.Call] = []

    class Visitor(ast.NodeVisitor):
        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            if node is function:
                self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            if node is function:
                self.generic_visit(node)

        def visit_Lambda(self, node: ast.Lambda) -> None:
            return

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            return

        def visit_Call(self, node: ast.Call) -> None:
            found.append(node)
            self.generic_visit(node)

    Visitor().visit(function)
    return found


def complexity_of(node: ast.AST) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.Assert)):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(len(child.values) - 1, 1)
        elif isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.IfExp)):
            score += 1
    return score


def match_brace(text: str, open_index: int, opener: str = "{", closer: str = "}") -> int:
    depth = 0
    index = open_index
    string: str | None = None
    while index < len(text):
        char = text[index]
        if string:
            if char == "\\":
                index += 2
                continue
            if char == string:
                string = None
            index += 1
            continue
        if char in {'"', "'", "`"}:
            string = char
            index += 1
            continue
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return len(text) - 1


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1
