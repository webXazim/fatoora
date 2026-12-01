#!/usr/bin/env python3
"""Install the pinned official ZATCA Java SDK runtime from a supplied ZIP.

The archive is obtained from ZATCA's download page by an authorized operator.
Only runtime files are installed; sample keys and certificates are excluded.
The vendor directory is gitignored and is baked into the isolated ZATCA image.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parent.parent
SDK_NAME = "zatca-einvoicing-sdk-Java-238-R3.4.8"
EXPECTED_ARCHIVE_SHA256 = "91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6"
DESTINATION = ROOT / "vendor" / "zatca_sdk" / SDK_NAME
JAR = "Apps/zatca-einvoicing-sdk-238-R3.4.8.jar"
REQUIRED = (
    JAR,
    "Apps/global.json",
    "Configuration/config.json",
    "Data/Schemas/xsds/UBL2.1/xsd/maindoc/UBL-Invoice-2.1.xsd",
    "Data/Rules/Schematrons/CEN-EN16931-UBL.xsl",
    "Data/Rules/Schematrons/20210819_ZATCA_E-invoice_Validation_Rules.xsl",
    "LICENSE.txt",
)
RUNTIME_PREFIXES = ("Apps/", "Configuration/", "Data/Schemas/", "Data/Rules/", "LICENSE.txt")
MAX_FILE_BYTES = 150 * 1024 * 1024
MAX_TOTAL_BYTES = 500 * 1024 * 1024


def safe_parts(name: str) -> tuple[str, ...]:
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or any(part in {"", ".", ".."} or ":" in part for part in path.parts):
        raise ValueError(f"unsafe SDK archive member: {name!r}")
    return path.parts


def install_archive(archive: Path, destination: Path = DESTINATION) -> dict[str, object]:
    if destination.exists():
        raise FileExistsError(f"SDK destination already exists: {destination}")
    archive_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        entries: list[tuple[zipfile.ZipInfo, tuple[str, ...]]] = []
        for info in source.infolist():
            parts = safe_parts(info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError(f"SDK archive contains a symlink: {info.filename!r}")
            if info.file_size > MAX_FILE_BYTES:
                raise ValueError(f"SDK archive member is too large: {info.filename!r}")
            entries.append((info, parts))
        if sum(info.file_size for info, _ in entries) > MAX_TOTAL_BYTES:
            raise ValueError("SDK archive exceeds the extraction size limit")
        roots = {parts[:-2] for info, parts in entries if not info.is_dir() and parts[-2:] == tuple(JAR.split("/"))}
        if len(roots) != 1:
            raise ValueError("archive must contain exactly one pinned ZATCA Java SDK runtime")
        root = next(iter(roots))
        staged = Path(tempfile.mkdtemp(prefix=".zatca-sdk-", dir=destination.parent))
        try:
            copied = 0
            for info, parts in entries:
                if info.is_dir() or parts[:len(root)] != root:
                    continue
                relative = "/".join(parts[len(root):])
                if not relative.startswith(RUNTIME_PREFIXES):
                    continue
                if relative.lower().endswith((".key", "priv-key.pem")):
                    continue
                target = staged.joinpath(*parts[len(root):])
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.open(info) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                copied += 1
            missing = [path for path in REQUIRED if not (staged / path).is_file() or (staged / path).stat().st_size == 0]
            if missing:
                raise ValueError(f"SDK runtime is missing required files: {', '.join(missing)}")
            manifest: dict[str, object] = {
                "sdk": SDK_NAME,
                "archive_sha256": archive_hash,
                "source": "https://sandbox.zatca.gov.sa/downloadSDK",
                "runtime_file_count": copied,
                "runtime_sha256": {
                    str(path.relative_to(staged)).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in sorted(staged.rglob("*")) if path.is_file()
                },
            }
            (staged / "source-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            os.replace(staged, destination)
            return manifest
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Official ZATCA Java SDK ZIP downloaded from ZATCA")
    args = parser.parse_args()
    actual_hash = hashlib.sha256(args.archive.read_bytes()).hexdigest()
    if actual_hash != EXPECTED_ARCHIVE_SHA256:
        parser.error(f"SDK archive SHA-256 mismatch: got {actual_hash}, expected {EXPECTED_ARCHIVE_SHA256}")
    manifest = install_archive(args.archive.resolve())
    print(f"Installed {manifest['sdk']} ({manifest['runtime_file_count']} runtime files)")
    print(f"Archive SHA-256: {manifest['archive_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
