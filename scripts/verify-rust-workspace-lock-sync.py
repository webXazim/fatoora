#!/usr/bin/env python3
"""Reject Rust workspace manifest/Cargo.lock direct-dependency drift before Docker build.

This deliberately validates local workspace package dependency names only. Cargo remains
source-of-truth for registry resolution/checksums during the --locked Docker build.
"""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "rust"
LOCK = ROOT / "Cargo.lock"


def lock_local_dependencies(text: str) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for block in text.split("[[package]]")[1:]:
        name_match = re.search(r'(?:^|\n)name = "([^"]+)"', block)
        if not name_match:
            continue
        name = name_match.group(1)
        # Only compare this repository's path/workspace packages. Registry packages can
        # legitimately have version-qualified names in lock dependency entries.
        if not name.startswith("docgen-"):
            continue
        deps_match = re.search(r'dependencies = \[(.*?)\]\n', block, re.S)
        deps: set[str] = set()
        if deps_match:
            for raw in re.findall(r'"([^"]+)"', deps_match.group(1)):
                deps.add(re.sub(r" [0-9].*$", "", raw))
        result[name] = deps
    return result


def manifest_dependencies(path: Path) -> tuple[str | None, set[str]]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    name = data.get("package", {}).get("name")
    deps: set[str] = set()
    for section in ("dependencies", "dev-dependencies", "build-dependencies"):
        for alias, value in data.get(section, {}).items():
            if isinstance(value, dict) and value.get("package"):
                deps.add(str(value["package"]))
            else:
                deps.add(alias)
    return name, deps


def main() -> int:
    if not LOCK.exists():
        print("Rust workspace lock verification FAILED")
        print("- missing rust/Cargo.lock")
        return 1
    locked = lock_local_dependencies(LOCK.read_text(encoding="utf-8"))
    errors: list[str] = []
    manifests = sorted(ROOT.glob("crates/*/Cargo.toml")) + sorted(ROOT.glob("services/*/Cargo.toml"))
    for path in manifests:
        name, expected = manifest_dependencies(path)
        if not name:
            continue
        actual = locked.get(name)
        if actual is None:
            errors.append(f"{path.relative_to(ROOT)}: package {name!r} is missing from Cargo.lock")
            continue
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        if missing:
            errors.append(f"{path.relative_to(ROOT)}: Cargo.lock is missing direct dependencies {missing}")
        if extra:
            errors.append(f"{path.relative_to(ROOT)}: Cargo.lock has stale direct dependencies {extra}")
    if errors:
        print("Rust workspace lock verification FAILED")
        for item in errors:
            print(f"- {item}")
        print("Regenerate rust/Cargo.lock after changing a Rust manifest, then commit it with the manifest change.")
        return 1
    print("PASS: Rust workspace manifests and Cargo.lock direct dependency graph are synchronized.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
