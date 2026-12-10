"""SQL CREATE TABLE extraction."""

from __future__ import annotations

import re

from app.utils.parsing import line_of, match_brace


def parse_sql(path: str, source: str) -> dict:
    entities = []
    pattern = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([`\"\[]?\w+[`\"\]]?)\s*\(", re.IGNORECASE)
    for match in pattern.finditer(source):
        open_index = source.find("(", match.end() - 1)
        end = match_brace(source, open_index, "(", ")")
        body = source[open_index + 1:end]
        name = match.group(1).strip('`"[]')
        fields, relationships = _columns(name, body)
        entities.append({
            "name": name,
            "class_name": name,
            "kind": "table",
            "technology": "sql",
            "start_line": line_of(source, match.start()),
            "end_line": line_of(source, end),
            "fields": fields,
            "relationships": relationships,
            "evidence_status": "verified",
            "extraction_method": "sql_create_table",
        })
    return _wrap(path, "sql", source, entities, ["sql"] if entities else [])


def _columns(table: str, body: str) -> tuple[list[dict], list[dict]]:
    fields = []
    relationships = []
    for part in _split(body):
        text = re.sub(r"--.*", "", part).strip()
        if not text:
            continue
        upper = text.upper()
        if upper.startswith("FOREIGN KEY"):
            rel = _table_fk(table, text)
            if rel:
                relationships.append(rel)
            continue
        if upper.startswith(("PRIMARY KEY", "UNIQUE", "CONSTRAINT", "CHECK", "INDEX", "KEY")):
            continue
        match = re.match(r"[`\"\[]?(\w+)[`\"\]]?\s+(.+)$", text, re.S)
        if not match:
            continue
        name, rest = match.group(1), match.group(2).strip()
        type_match = re.match(r"([A-Za-z]+(?:\s*\([^)]*\))?)", rest)
        data_type = type_match.group(1) if type_match else "unknown"
        fk = None
        ref = re.search(r"REFERENCES\s+([`\"\[]?\w+)[`\"\]]?\s*\(([^)]+)\)", rest, re.I)
        if ref:
            ref_table = ref.group(1).strip('`"[]')
            ref_col = ref.group(2).strip().strip('`"[]')
            fk = f"{ref_table}.{ref_col}"
            relationships.append({
                "source": table, "attribute": name, "target": ref_table,
                "target_field": ref_col, "kind": "foreign_key",
                "explicit": True, "evidence_status": "verified",
            })
        primary = "PRIMARY KEY" in rest.upper()
        fields.append({
            "name": name,
            "data_type": data_type,
            "primary_key": primary,
            "nullable": "NOT NULL" not in rest.upper() and not primary,
            "unique": "UNIQUE" in rest.upper() or primary,
            "default": _default(rest),
            "foreign_key": fk,
            "required": "NOT NULL" in rest.upper() or primary,
            "evidence_status": "verified",
        })
    return fields, relationships


def _table_fk(table: str, text: str) -> dict | None:
    match = re.search(
        r"FOREIGN\s+KEY\s*\(([^)]+)\)\s*REFERENCES\s+([`\"\[]?\w+)[`\"\]]?\s*\(([^)]+)\)",
        text,
        re.I,
    )
    if not match:
        return None
    return {
        "source": table,
        "attribute": match.group(1).strip().strip('`"[]'),
        "target": match.group(2).strip('`"[]'),
        "target_field": match.group(3).strip().strip('`"[]'),
        "kind": "foreign_key",
        "explicit": True,
        "evidence_status": "verified",
    }


def _default(rest: str):
    match = re.search(r"DEFAULT\s+('(?:[^']*)'|\"(?:[^\"]*)\"|\S+)", rest, re.I)
    if not match:
        return None
    return match.group(1).strip("'\"")


def _split(body: str) -> list[str]:
    parts, current, depth = [], [], 0
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current))
    return parts


def parse_prisma(path: str, source: str) -> dict:
    entities = []
    for match in re.finditer(r"model\s+(\w+)\s*\{", source):
        open_index = source.find("{", match.start())
        end = match_brace(source, open_index)
        body = source[open_index + 1:end]
        fields = []
        relationships = []
        for line in body.splitlines():
            stripped = line.split("//")[0].strip()
            if not stripped or stripped.startswith("@@"):
                continue
            parts = stripped.split()
            if len(parts) < 2 or not re.match(r"^[A-Za-z_]\w*$", parts[0]):
                continue
            name, data_type = parts[0], parts[1]
            attributes = " ".join(parts[2:])
            fk = None
            relation = re.search(r"@relation\([^)]*fields:\s*\[(\w+)\][^)]*references:\s*\[(\w+)\]", attributes)
            target_type = data_type.rstrip("[]?" )
            if relation or (target_type[:1].isupper() and target_type not in {"String", "Int", "Boolean", "DateTime", "Float", "Decimal", "Json", "BigInt", "Bytes"}):
                relationships.append({
                    "source": match.group(1),
                    "attribute": name,
                    "target": target_type,
                    "kind": "prisma_relation",
                    "explicit": True,
                    "evidence_status": "verified" if "@relation" in attributes or relation else "inferred",
                })
            fields.append({
                "name": name,
                "data_type": data_type,
                "primary_key": "@id" in attributes,
                "nullable": data_type.endswith("?"),
                "unique": "@unique" in attributes or "@id" in attributes,
                "default": _prisma_default(attributes),
                "foreign_key": fk,
                "required": not data_type.endswith("?"),
                "evidence_status": "verified",
            })
        entities.append({
            "name": match.group(1), "class_name": match.group(1), "kind": "table", "technology": "prisma",
            "start_line": line_of(source, match.start()), "end_line": line_of(source, end),
            "fields": fields, "relationships": relationships, "evidence_status": "verified",
            "extraction_method": "prisma_schema",
        })
    return _wrap(path, "prisma", source, entities, ["prisma"] if entities else [])


def _prisma_default(attributes: str):
    match = re.search(r"@default\(([^)]+)\)", attributes)
    return match.group(1) if match else None


def _wrap(path: str, language: str, source: str, entities: list, hints: list) -> dict:
    return {
        "path": path, "language": language, "semantic": True, "parse_error": None,
        "lines": source.count("\n") + 1,
        "nonblank": len([line for line in source.splitlines() if line.strip()]),
        "docstring": "", "imports": [], "symbols": [], "routers": [], "apps": [],
        "endpoints": [], "includes": [], "entities": entities, "schemas": [],
        "hints": hints, "env_vars": [], "frontend_calls": [], "extraction_method": language,
    }
