#!/usr/bin/env python3
"""Fail fast when an explicitly named Django model index exceeds 30 chars.

Django's portable system checks cap explicit Index names at 30 characters even
when the production database accepts longer identifiers. Historical migrations
are intentionally not scanned: already-applied releases may legitimately
contain the old name and a later RenameIndex migration can reconcile it.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
violations: list[str] = []
checked = 0

for path in sorted((ROOT / "apps").rglob("models.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_index = (
            isinstance(func, ast.Attribute) and func.attr == "Index"
        ) or (
            isinstance(func, ast.Name) and func.id == "Index"
        )
        if not is_index:
            continue
        for kw in node.keywords:
            if kw.arg != "name" or not isinstance(kw.value, ast.Constant) or not isinstance(kw.value.value, str):
                continue
            checked += 1
            name = kw.value.value
            if len(name) > 30:
                rel = path.relative_to(ROOT)
                violations.append(f"{rel}:{node.lineno}: {name!r} is {len(name)} characters")

if violations:
    raise SystemExit(
        "Explicit Django model index names must be <= 30 characters:\n" + "\n".join(violations)
    )

print(f"Django index-name verification passed: {checked} explicitly named model indexes are <= 30 characters.")
