#!/usr/bin/env python3
"""Fail when raw migration SQL contains psycopg-unsafe literal percent signs.

Django's PostgreSQL SchemaEditor sends SQL through psycopg's client-side query
composer. In a literal SQL string, PostgreSQL syntax such as ``%ROWTYPE`` and
PL/pgSQL ``RAISE ... '%'`` placeholders must therefore be written as ``%%`` in
the Python string so psycopg emits one literal percent sign to PostgreSQL.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
violations: list[str] = []
checked = 0


def unsafe_percent_offsets(text: str, allow_placeholders: bool) -> list[int]:
    bad: list[int] = []
    i = 0
    while i < len(text):
        if text[i] != "%":
            i += 1
            continue
        if i + 1 < len(text) and text[i + 1] == "%":
            i += 2
            continue
        if allow_placeholders and i + 1 < len(text) and text[i + 1] in "sbt":
            i += 2
            continue
        bad.append(i)
        i += 1
    return bad


for path in sorted((ROOT / "apps").glob("*/migrations/*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "execute"):
            continue
        if not node.args:
            continue
        sql_arg = node.args[0]
        if not (isinstance(sql_arg, ast.Constant) and isinstance(sql_arg.value, str)):
            continue
        checked += 1
        # A second positional argument means explicit psycopg placeholders may
        # be intentional. Literal percent signs must still be doubled.
        allow_placeholders = len(node.args) >= 2
        for offset in unsafe_percent_offsets(sql_arg.value, allow_placeholders):
            line = node.lineno + sql_arg.value[:offset].count("\n")
            excerpt = sql_arg.value[max(0, offset - 24): offset + 28].replace("\n", "\\n")
            violations.append(f"{path.relative_to(ROOT)}:{line}: unsafe '%' near {excerpt!r}")

if violations:
    raise SystemExit(
        "Raw migration SQL contains psycopg-unsafe literal percent signs. "
        "Use %% for literals passed through schema_editor.execute():\n" + "\n".join(violations)
    )

print(f"Migration SQL percent-escaping verification passed: {checked} literal schema_editor.execute() statements checked.")
