from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import transaction
from django.utils import timezone

from .enums import (
    LetterheadSelectionMode,
    PaperLayout,
    PaperOrientation,
    PaperSize,
    VerificationFooterMode,
)
from .models import Document, DocumentOutputPreference, LetterheadDefault, LetterheadProfile, LetterheadVersion


@dataclass(frozen=True)
class ResolvedPageMargins:
    top: str
    right: str
    bottom: str
    left: str


@dataclass(frozen=True)
class ResolvedDocumentOutput:
    paper_layout: str
    verification_footer: str
    paper_size: str
    orientation: str
    letterhead_selection: str
    letterhead_profile_id: str | None
    letterhead_version_id: str | None
    letterhead_page_mode: str | None
    first_page_index: int | None
    continuation_page_index: int | None
    first_margins_mm: ResolvedPageMargins | None
    continuation_margins_mm: ResolvedPageMargins | None
    calibration_revision: int
    source: Literal["typed", "legacy-ui-state", "default"]


def _legacy_value(document: Document, key: str, allowed: set[str], default: str) -> str:
    ui_state = document.ui_state if isinstance(document.ui_state, dict) else {}
    value = str(ui_state.get(key, "")).strip().lower()
    return value if value in allowed else default


def _typed_preference(document: Document) -> DocumentOutputPreference | None:
    try:
        return document.output_preference
    except ObjectDoesNotExist:
        return None


def _active_profile(profile: LetterheadProfile | None) -> LetterheadProfile | None:
    if profile is None or not profile.is_active or profile.archived_at is not None:
        return None
    return profile


def _current_ready_version(profile: LetterheadProfile | None) -> LetterheadVersion | None:
    profile = _active_profile(profile)
    if profile is None:
        return None
    version = profile.current_version
    if version is None or version.status != "ready":
        return None
    return version


def _resolve_default_profile(document: Document) -> LetterheadProfile | None:
    if not document.business_id:
        return None
    rules = LetterheadDefault.objects.select_related("profile", "profile__current_version").filter(
        business_id=document.business_id,
        profile__is_active=True,
        profile__archived_at__isnull=True,
    )
    if document.definition_id:
        specific = rules.filter(definition_id=document.definition_id).first()
        if specific:
            return specific.profile
    fallback = rules.filter(definition__isnull=True).first()
    return fallback.profile if fallback else None


def _margins(version: LetterheadVersion | None, prefix: str) -> ResolvedPageMargins | None:
    if version is None:
        return None
    return ResolvedPageMargins(
        top=str(getattr(version, f"{prefix}_top_mm")),
        right=str(getattr(version, f"{prefix}_right_mm")),
        bottom=str(getattr(version, f"{prefix}_bottom_mm")),
        left=str(getattr(version, f"{prefix}_left_mm")),
    )


def _calibration_revision(version: LetterheadVersion | None) -> int:
    if version is None or not isinstance(version.metadata, dict):
        return 0
    try:
        return max(int(version.metadata.get("calibration_revision", 0)), 0)
    except (TypeError, ValueError):
        return 0


def resolve_document_output(document: Document) -> ResolvedDocumentOutput:
    """Resolve output settings without breaking legacy builder drafts.

    During the staged rollout, typed preferences take precedence. If no typed
    row exists, the current `ui_state.layout/footer` contract remains valid.
    Auto-selected letterheads resolve document-type default first and then the
    business-wide default. Only READY current versions are returned for auto
    selection so a half-processed upload cannot reach the renderer.
    """

    preference = _typed_preference(document)
    if preference is None:
        blank = _legacy_value(document, "layout", {PaperLayout.STANDARD, PaperLayout.LETTERHEAD}, PaperLayout.STANDARD) == PaperLayout.LETTERHEAD and _legacy_value(document, "letterhead_selection", {"auto", "blank"}, "auto") == "blank"
        return ResolvedDocumentOutput(
            paper_layout=_legacy_value(document, "layout", {PaperLayout.STANDARD, PaperLayout.LETTERHEAD}, PaperLayout.STANDARD),
            verification_footer=_legacy_value(document, "footer", {VerificationFooterMode.FULL, VerificationFooterMode.MINIMAL}, VerificationFooterMode.FULL),
            paper_size=PaperSize.A4,
            orientation=PaperOrientation.PORTRAIT,
            letterhead_selection=LetterheadSelectionMode.BLANK if blank else LetterheadSelectionMode.AUTO,
            letterhead_profile_id=None,
            letterhead_version_id=None,
            letterhead_page_mode=None,
            first_page_index=None,
            continuation_page_index=None,
            first_margins_mm=ResolvedPageMargins("45", "12", "20", "12") if blank else None,
            continuation_margins_mm=ResolvedPageMargins("20", "12", "20", "12") if blank else None,
            calibration_revision=0,
            source="legacy-ui-state" if isinstance(document.ui_state, dict) and ("layout" in document.ui_state or "footer" in document.ui_state) else "default",
        )

    # A locked preference is historical evidence. Its pinned version must remain
    # resolvable even if the business later archives or replaces the profile.
    if preference.locked_at and preference.letterhead_version_id:
        profile = preference.letterhead_profile
        version = preference.letterhead_version
    else:
        profile = _active_profile(preference.letterhead_profile)
        version = preference.letterhead_version

    blank = preference.paper_layout == PaperLayout.LETTERHEAD and preference.letterhead_selection == LetterheadSelectionMode.BLANK
    if blank:
        profile = None
        version = None
    elif preference.paper_layout == PaperLayout.LETTERHEAD:
        if not preference.locked_at and preference.letterhead_selection == LetterheadSelectionMode.AUTO and profile is None:
            profile = _resolve_default_profile(document)
        if version is None:
            version = _current_ready_version(profile)
    else:
        profile = None
        version = None

    return ResolvedDocumentOutput(
        paper_layout=preference.paper_layout,
        verification_footer=preference.verification_footer,
        paper_size=preference.paper_size,
        orientation=preference.orientation,
        letterhead_selection=preference.letterhead_selection,
        letterhead_profile_id=str(profile.id) if profile else None,
        letterhead_version_id=str(version.id) if version else None,
        letterhead_page_mode=version.page_mode if version else None,
        first_page_index=int(version.first_page_index) if version else None,
        continuation_page_index=int(version.continuation_page_index) if version and version.continuation_page_index is not None else None,
        first_margins_mm=ResolvedPageMargins("45", "12", "20", "12") if blank else _margins(version, "first"),
        continuation_margins_mm=ResolvedPageMargins("20", "12", "20", "12") if blank else _margins(version, "continuation"),
        calibration_revision=_calibration_revision(version),
        source="typed",
    )


@transaction.atomic
def freeze_document_output(document: Document, *, actor=None) -> DocumentOutputPreference:
    """Freeze the exact renderer-facing output contract for an issued document.

    Drafts may follow business/document-type defaults and a profile's current
    version. Issuance resolves that mutable selection exactly once and pins the
    concrete letterhead version. Standard output is frozen as Standard as well,
    so later business branding changes cannot rewrite historical output.
    """
    locked_document = (
        Document.objects.select_for_update()
        .select_related("definition", "business")
        .get(pk=document.pk)
    )
    preference = (
        DocumentOutputPreference.objects.select_for_update()
        .select_related("letterhead_profile", "letterhead_version")
        .filter(document=locked_document)
        .first()
    )
    if preference and preference.locked_at:
        return preference

    ui_state = locked_document.ui_state if isinstance(locked_document.ui_state, dict) else {}
    if preference is None:
        preference = DocumentOutputPreference(
            document=locked_document,
            paper_layout=_legacy_value(
                locked_document,
                "layout",
                {PaperLayout.STANDARD, PaperLayout.LETTERHEAD},
                PaperLayout.STANDARD,
            ),
            verification_footer=_legacy_value(
                locked_document,
                "footer",
                {VerificationFooterMode.FULL, VerificationFooterMode.MINIMAL},
                VerificationFooterMode.FULL,
            ),
            letterhead_selection=_legacy_value(locked_document, "letterhead_selection", {LetterheadSelectionMode.AUTO, LetterheadSelectionMode.BLANK}, LetterheadSelectionMode.AUTO),
            paper_size=PaperSize.A4,
            orientation=PaperOrientation.PORTRAIT,
            created_by=actor,
        )

    if preference.paper_layout == PaperLayout.LETTERHEAD and preference.letterhead_selection == LetterheadSelectionMode.BLANK:
        preference.letterhead_profile = None
        preference.letterhead_version = None
    elif preference.paper_layout == PaperLayout.LETTERHEAD:
        profile = preference.letterhead_profile
        version = preference.letterhead_version
        if version is None:
            if preference.letterhead_selection == LetterheadSelectionMode.AUTO:
                profile = _resolve_default_profile(locked_document)
            else:
                profile = _active_profile(profile)
            version = _current_ready_version(profile)
        if profile is None or version is None or version.status != "ready":
            raise ValidationError(
                "Letterhead output cannot be issued until a render-ready letterhead is selected."
            )
        if version.profile_id != profile.id:
            raise ValidationError("The selected letterhead version does not belong to its profile.")
        preference.letterhead_profile = profile
        preference.letterhead_version = version
        preference.paper_size = version.paper_size
        preference.orientation = version.orientation
    else:
        preference.letterhead_selection = LetterheadSelectionMode.AUTO
        preference.letterhead_profile = None
        preference.letterhead_version = None

    now = timezone.now()
    metadata = dict(preference.metadata or {})
    metadata.update(
        {
            "output_freeze_authority": "upgrade114",
            "frozen_for_issue": True,
            "frozen_paper_layout": preference.paper_layout,
            "frozen_letterhead_selection": preference.letterhead_selection,
            "frozen_verification_footer": preference.verification_footer,
            "legacy_source": bool(ui_state.get("layout") or ui_state.get("footer")),
        }
    )
    if actor is not None:
        metadata["frozen_by_user_id"] = actor.pk
    if preference.letterhead_profile_id:
        metadata["frozen_letterhead_profile_id"] = str(preference.letterhead_profile_id)
    if preference.letterhead_version_id:
        metadata["frozen_letterhead_version_id"] = str(preference.letterhead_version_id)
    preference.metadata = metadata
    preference.locked_at = now
    preference.updated_by = actor
    preference.full_clean()
    preference.save()
    return preference
