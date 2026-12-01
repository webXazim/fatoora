#!/usr/bin/env python3
"""Prepare only shared document storage; never change ZATCA secret ownership."""
import argparse
import os
from pathlib import Path
import stat


def prepare_document_media(root: Path, group: int = 1000) -> None:
    root = root.absolute()
    # Refuse symlinked mount/path components before changing any permissions.
    for path in (root, *root.parents):
        if path.is_symlink():
            raise ValueError(f"Document storage must not use symlinks: {path}")
    root.mkdir(parents=True, exist_ok=True)
    documents = root / "documents"
    paths = [documents, *(documents / name for name in ("attachments", "artifacts", "letterheads"))]
    for path in paths:
        if path.is_symlink():
            raise ValueError(f"Document storage must not use symlinks: {path}")
        path.mkdir(exist_ok=True)
    letterheads = documents / "letterheads"
    # Repair existing versions as well as new/empty volumes, without following
    # links, rewriting source bytes, or changing the UID of historical files.
    for directory, children, files in os.walk(letterheads, followlinks=False):
        for name in children + files:
            path = Path(directory) / name
            mode = path.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError(f"Unsupported entry in private letterhead storage: {path}")
            paths.append(path)
    for path in paths:
        os.chown(path, -1, group, follow_symlinks=False)
        mode = 0o2770 if path.is_dir() else 0o660
        os.chmod(path, mode, follow_symlinks=False)
        if stat.S_IMODE(path.stat().st_mode) != mode or path.stat().st_gid != group:
            raise PermissionError(f"Private storage permissions were not applied: {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/app/media"))
    args = parser.parse_args()
    prepare_document_media(args.root)
    print("Private document media prepared (shared group 1000; letterhead versions preserved).")
