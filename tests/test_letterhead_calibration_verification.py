from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.documents.output_preferences import resolve_document_output


ROOT = Path(__file__).resolve().parents[1]
verify_geometry = runpy.run_path(str(ROOT / "scripts/verify-letterhead-calibration-upgrade111.py"))["calibrated_geometry_resolved"]


def source(first='_margins(version, "first")', continuation='_margins(version, "continuation")', revision='_calibration_revision(version)'):
    return f"""
class ResolvedPageMargins: pass
def resolve_document_output(document):
    return ResolvedDocumentOutput(
        first_margins_mm = {first},
        continuation_margins_mm = {continuation},
        calibration_revision = {revision},
    )
"""


def test_verifier_accepts_calibrated_margins_with_blank_paper_branch():
    assert verify_geometry(source())
    assert verify_geometry(source(
        first='ResolvedPageMargins("45", "12", "20", "12") if blank else _margins(version, "first")',
        continuation='ResolvedPageMargins("20", "12", "20", "12") if blank else _margins(version, "continuation")',
    ))
    assert verify_geometry((ROOT / "apps/documents/output_preferences.py").read_text(encoding="utf-8"))


@pytest.mark.parametrize("changed", [
    {"first": "None"},
    {"continuation": "None"},
    {"first": '_margins(version, "continuation")'},
    {"continuation": '_margins(version, "first")'},
    {"revision": "0"},
    {"revision": "_calibration_revision(other_version)"},
])
def test_verifier_still_rejects_missing_or_incorrect_calibration(changed):
    assert not verify_geometry(source(**changed))


def test_verifier_rejects_tokens_that_are_only_comments():
    assert not verify_geometry(source(first="None") + '\n# first_margins_mm=_margins(version, "first")\n')
    assert not verify_geometry("invalid Python (")


def test_uploaded_letterhead_keeps_both_page_margins_and_revision():
    profile = SimpleNamespace(id="profile-id", is_active=True, archived_at=None)
    version = SimpleNamespace(
        id="version-id", page_mode="first_continuation", first_page_index=0, continuation_page_index=1,
        first_top_mm=47, first_right_mm=13, first_bottom_mm=21, first_left_mm=14,
        continuation_top_mm=23, continuation_right_mm=15, continuation_bottom_mm=22, continuation_left_mm=16,
        metadata={"calibration_revision": 7},
    )
    preference = SimpleNamespace(
        paper_layout="letterhead", letterhead_selection="explicit", locked_at=None,
        letterhead_profile=profile, letterhead_version=version,
        verification_footer="full", paper_size="a4", orientation="portrait",
    )
    with patch("apps.documents.output_preferences._typed_preference", return_value=preference):
        output = resolve_document_output(SimpleNamespace())
    assert output.first_margins_mm.top == "47"
    assert output.first_margins_mm.left == "14"
    assert output.continuation_margins_mm.top == "23"
    assert output.continuation_margins_mm.right == "15"
    assert output.calibration_revision == 7
    assert output.letterhead_version_id == "version-id"
