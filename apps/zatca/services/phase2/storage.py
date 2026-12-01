from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rest_framework.exceptions import ValidationError

from apps.zatca.services.phase2.config import get_artifact_root
from apps.zatca.services.shared.helpers import sha256_hex


@dataclass(frozen=True, slots=True)
class StoredArtifactSummary:
    reference: str
    exists: bool
    kind: str
    size_bytes: int = 0
    sha256: str = ""
    path_scope: str = "phase2_artifact_root"

    def as_dict(self) -> dict[str, Any]:
        return {
            "reference": self.reference,
            "exists": self.exists,
            "kind": self.kind,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "path_scope": self.path_scope,
        }


def _safe_relative_path(reference: str) -> Path:
    ref = str(reference or "").strip().replace("\\", "/").lstrip("/")
    if not ref:
        raise ValidationError({"artifact": "Artifact reference is empty."})
    relative = Path(ref)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValidationError({"artifact": "Unsafe artifact reference."})
    return relative


def _resolve_under_root(root: Path, relative: Path) -> Path:
    root_resolved = root.resolve()
    full_path = (root / relative).resolve()
    try:
        full_path.relative_to(root_resolved)
    except ValueError as exc:
        raise ValidationError({"artifact": "Artifact reference escapes the configured storage root."}) from exc
    return full_path


def read_phase2_artifact(reference: str) -> bytes:
    full_path = _resolve_under_root(get_artifact_root(), _safe_relative_path(reference))
    if not full_path.exists() or not full_path.is_file():
        raise ValidationError({"artifact": "Stored artifact was not found."})
    return full_path.read_bytes()


def summarize_phase2_artifact(reference: str, *, kind: str = "") -> StoredArtifactSummary:
    ref = str(reference or "").strip()
    if not ref:
        return StoredArtifactSummary(reference="", exists=False, kind=kind)
    try:
        full_path = _resolve_under_root(get_artifact_root(), _safe_relative_path(ref))
        if not full_path.exists() or not full_path.is_file():
            return StoredArtifactSummary(reference=ref, exists=False, kind=kind)
        content = full_path.read_bytes()
        return StoredArtifactSummary(
            reference=ref,
            exists=True,
            kind=kind,
            size_bytes=len(content),
            sha256=sha256_hex(content),
        )
    except Exception:
        return StoredArtifactSummary(reference=ref, exists=False, kind=kind)


def build_phase2_artifact_integrity_summary(record) -> dict[str, Any]:
    if record is None:
        return {"available": False, "artifacts": []}
    artifact_specs = (
        ("xml_artifact_path", "generated_xml"),
        ("signed_xml_artifact_path", "signed_xml"),
        ("submitted_xml_artifact_path", "submitted_xml"),
        ("cleared_xml_artifact_path", "cleared_xml"),
    )
    artifacts = [
        summarize_phase2_artifact(str(getattr(record, field, "") or ""), kind=kind).as_dict()
        for field, kind in artifact_specs
        if str(getattr(record, field, "") or "").strip()
    ]
    return {
        "available": bool(artifacts),
        "artifacts": artifacts,
        "all_existing": bool(artifacts) and all(item.get("exists") for item in artifacts),
        "policy": "Django performs read-only integrity inspection under the Phase 2 artifact root; Rust owns artifact writes and all secret material.",
    }
