from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable

from .enums import (
    DocumentStatus,
    LetterheadPageMode,
    LetterheadVersionStatus,
    PaperLayout,
)
from .models import (
    Document,
    DocumentArtifact,
    DocumentAttachment,
    DocumentOutputPreference,
    LetterheadDefault,
    LetterheadProfile,
    LetterheadVersion,
)


PAPER_MM: dict[tuple[str, str], tuple[Decimal, Decimal]] = {
    ("a4", "portrait"): (Decimal("210"), Decimal("297")),
    ("a4", "landscape"): (Decimal("297"), Decimal("210")),
    ("letter", "portrait"): (Decimal("215.90"), Decimal("279.40")),
    ("letter", "landscape"): (Decimal("279.40"), Decimal("215.90")),
    ("legal", "portrait"): (Decimal("215.90"), Decimal("355.60")),
    ("legal", "landscape"): (Decimal("355.60"), Decimal("215.90")),
}
MIN_SAFE_WIDTH_MM = Decimal("80")
MIN_SAFE_HEIGHT_MM = Decimal("90")
VALID_LAYOUTS = {"standard", "letterhead"}
VALID_SELECTIONS = {"auto", "explicit", "blank"}
VALID_FOOTERS = {"full", "minimal"}
VALID_PAPER_SIZES = {"a4", "letter", "legal"}
VALID_ORIENTATIONS = {"portrait", "landscape"}
VALID_VERSION_STATUSES = {"draft", "processing", "ready", "failed"}


@dataclass(frozen=True)
class OutputIntegrityIssue:
    code: str
    severity: str
    message: str
    object_type: str
    object_id: str
    business_id: str | None = None
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "object_type": self.object_type,
            "object_id": self.object_id,
            "business_id": self.business_id,
            "details": self.details,
        }


@dataclass
class OutputIntegrityReport:
    issues: list[OutputIntegrityIssue] = field(default_factory=list)
    scanned: dict[str, int] = field(default_factory=dict)
    storage_checked: bool = False
    checksums_verified: bool = False

    def add(
        self,
        *,
        code: str,
        severity: str,
        message: str,
        object_type: str,
        object_id,
        business_id=None,
        **details,
    ) -> None:
        self.issues.append(
            OutputIntegrityIssue(
                code=code,
                severity=severity,
                message=message,
                object_type=object_type,
                object_id=str(object_id),
                business_id=str(business_id) if business_id else None,
                details=details,
            )
        )

    @property
    def critical_count(self) -> int:
        return sum(1 for issue in self.issues if issue.severity == "critical")

    @property
    def warning_count(self) -> int:
        return sum(1 for issue in self.issues if issue.severity == "warning")

    @property
    def ok(self) -> bool:
        return self.critical_count == 0

    def as_dict(self, *, limit: int | None = None) -> dict:
        issues = self.issues if limit is None else self.issues[: max(int(limit), 0)]
        return {
            "ok": self.ok,
            "critical_count": self.critical_count,
            "warning_count": self.warning_count,
            "issue_count": len(self.issues),
            "scanned": dict(self.scanned),
            "storage_checked": self.storage_checked,
            "checksums_verified": self.checksums_verified,
            "issues": [issue.as_dict() for issue in issues],
            "issues_truncated": limit is not None and len(self.issues) > len(issues),
        }


def _business_filter(queryset, business_id: str | None, field: str = "business_id"):
    if not business_id:
        return queryset
    return queryset.filter(**{field: business_id})



def _version_business_id(version: LetterheadVersion):
    return getattr(version.profile, "business_id", None)


def _safe_area_valid(version: LetterheadVersion, prefix: str) -> tuple[bool, dict]:
    geometry = PAPER_MM.get((str(version.paper_size), str(version.orientation)))
    if geometry is None:
        return False, {"reason": "unsupported_paper_geometry"}
    width, height = geometry
    top = Decimal(str(getattr(version, f"{prefix}_top_mm")))
    right = Decimal(str(getattr(version, f"{prefix}_right_mm")))
    bottom = Decimal(str(getattr(version, f"{prefix}_bottom_mm")))
    left = Decimal(str(getattr(version, f"{prefix}_left_mm")))
    if any(value < 0 for value in (top, right, bottom, left)):
        return False, {"reason": "negative_margin"}
    safe_width = width - left - right
    safe_height = height - top - bottom
    return (
        safe_width >= MIN_SAFE_WIDTH_MM and safe_height >= MIN_SAFE_HEIGHT_MM,
        {
            "safe_width_mm": str(safe_width),
            "safe_height_mm": str(safe_height),
            "minimum_width_mm": str(MIN_SAFE_WIDTH_MM),
            "minimum_height_mm": str(MIN_SAFE_HEIGHT_MM),
        },
    )


def _iter_file_chunks(field_file, chunk_size: int = 1024 * 1024) -> Iterable[bytes]:
    with field_file.storage.open(field_file.name, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            yield chunk


def _verify_source_checksum(version: LetterheadVersion) -> tuple[bool, str]:
    if not version.source_file or not version.source_file.name:
        return False, "missing_source_file"
    digest = hashlib.sha256()
    for chunk in _iter_file_chunks(version.source_file):
        digest.update(chunk)
    actual = digest.hexdigest()
    expected = str(version.checksum or "").strip().lower()
    return bool(expected) and actual == expected, actual


def audit_document_output_integrity(
    *,
    business_id: str | None = None,
    check_storage: bool = False,
    verify_checksums: bool = False,
) -> OutputIntegrityReport:
    """Audit CS Fatoora document-output invariants without mutating production data.

    Database checks run by default. Storage existence/checksum checks are opt-in
    because object-storage reads can be expensive. `verify_checksums` implies
    storage checks and streams the original source asset rather than loading it
    into memory.
    """

    report = OutputIntegrityReport(
        storage_checked=bool(check_storage or verify_checksums),
        checksums_verified=bool(verify_checksums),
    )

    profiles = _business_filter(
        LetterheadProfile.objects.select_related("current_version"), business_id
    )
    report.scanned["letterhead_profiles"] = profiles.count()
    for profile in profiles.iterator(chunk_size=250):
        if profile.archived_at is not None and profile.is_active:
            report.add(
                code="profile_archived_but_active",
                severity="critical",
                message="Archived letterhead profile is still marked active.",
                object_type="LetterheadProfile",
                object_id=profile.id,
                business_id=profile.business_id,
            )
        current = profile.current_version
        if current is not None and current.profile_id != profile.id:
            report.add(
                code="profile_current_version_cross_profile",
                severity="critical",
                message="Letterhead profile current_version points to another profile.",
                object_type="LetterheadProfile",
                object_id=profile.id,
                business_id=profile.business_id,
                current_version_id=str(current.id),
            )
        if profile.is_active and profile.archived_at is None:
            if current is None:
                report.add(
                    code="active_profile_without_current_version",
                    severity="warning",
                    message="Active letterhead has no current version and cannot be selected for rendering.",
                    object_type="LetterheadProfile",
                    object_id=profile.id,
                    business_id=profile.business_id,
                )
            elif current.status != LetterheadVersionStatus.READY:
                report.add(
                    code="active_profile_current_version_not_ready",
                    severity="critical",
                    message="Active letterhead current version is not render-ready.",
                    object_type="LetterheadProfile",
                    object_id=profile.id,
                    business_id=profile.business_id,
                    current_version_id=str(current.id),
                    current_version_status=str(current.status),
                )

    versions = LetterheadVersion.objects.select_related("profile")
    if business_id:
        versions = versions.filter(profile__business_id=business_id)
    report.scanned["letterhead_versions"] = versions.count()
    for version in versions.iterator(chunk_size=250):
        business = _version_business_id(version)
        if str(version.status) not in VALID_VERSION_STATUSES:
            report.add(
                code="letterhead_version_status_unknown",
                severity="critical",
                message="Letterhead version uses an unsupported processing status.",
                object_type="LetterheadVersion",
                object_id=version.id,
                business_id=business,
                status=str(version.status),
            )
        if str(version.paper_size) not in VALID_PAPER_SIZES or str(version.orientation) not in VALID_ORIENTATIONS:
            report.add(
                code="letterhead_version_paper_geometry_unknown",
                severity="critical",
                message="Letterhead version uses an unsupported paper size or orientation.",
                object_type="LetterheadVersion",
                object_id=version.id,
                business_id=business,
                paper_size=str(version.paper_size),
                orientation=str(version.orientation),
            )
        if int(version.version or 0) < 1 or int(version.page_count or 0) < 1:
            report.add(
                code="letterhead_version_invalid_page_numbers",
                severity="critical",
                message="Letterhead version/page count is outside the supported range.",
                object_type="LetterheadVersion",
                object_id=version.id,
                business_id=business,
            )
        if not 1 <= int(version.first_page_index or 0) <= int(version.page_count or 0):
            report.add(
                code="letterhead_first_page_out_of_range",
                severity="critical",
                message="Letterhead first-page source index does not exist in the asset.",
                object_type="LetterheadVersion",
                object_id=version.id,
                business_id=business,
            )
        if version.page_mode == LetterheadPageMode.SINGLE:
            if version.continuation_page_index is not None:
                report.add(
                    code="single_page_letterhead_has_continuation_index",
                    severity="critical",
                    message="Single-page letterhead unexpectedly stores a continuation page index.",
                    object_type="LetterheadVersion",
                    object_id=version.id,
                    business_id=business,
                )
        elif version.page_mode == LetterheadPageMode.FIRST_CONTINUATION:
            continuation = int(version.continuation_page_index or 0)
            if int(version.page_count or 0) < 2 or not 1 <= continuation <= int(version.page_count or 0):
                report.add(
                    code="continuation_page_out_of_range",
                    severity="critical",
                    message="First/continuation letterhead does not have a valid continuation source page.",
                    object_type="LetterheadVersion",
                    object_id=version.id,
                    business_id=business,
                )
        else:
            report.add(
                code="letterhead_page_mode_unknown",
                severity="critical",
                message="Letterhead version uses an unsupported page mode.",
                object_type="LetterheadVersion",
                object_id=version.id,
                business_id=business,
                page_mode=str(version.page_mode),
            )

        for prefix in ("first", "continuation"):
            valid, details = _safe_area_valid(version, prefix)
            if not valid:
                report.add(
                    code=f"letterhead_{prefix}_safe_area_invalid",
                    severity="critical",
                    message=f"Letterhead {prefix} page safe area is too small or invalid.",
                    object_type="LetterheadVersion",
                    object_id=version.id,
                    business_id=business,
                    **details,
                )

        if version.status == LetterheadVersionStatus.READY:
            source_name = getattr(version.source_file, "name", "") or ""
            render_name = getattr(version.render_file, "name", "") or ""
            if not source_name or not render_name:
                report.add(
                    code="ready_letterhead_asset_missing_reference",
                    severity="critical",
                    message="Render-ready letterhead has no source/render asset reference.",
                    object_type="LetterheadVersion",
                    object_id=version.id,
                    business_id=business,
                )
            if not str(version.checksum or "").strip():
                report.add(
                    code="ready_letterhead_checksum_missing",
                    severity="critical",
                    message="Render-ready letterhead is missing its source checksum.",
                    object_type="LetterheadVersion",
                    object_id=version.id,
                    business_id=business,
                )
            if check_storage or verify_checksums:
                for label, field_file in (("source", version.source_file), ("render", version.render_file)):
                    name = getattr(field_file, "name", "") or ""
                    if not name:
                        continue
                    try:
                        exists = field_file.storage.exists(name)
                    except Exception as exc:  # storage outage is an operational failure
                        report.add(
                            code="letterhead_storage_check_failed",
                            severity="critical",
                            message="Letterhead storage could not be queried.",
                            object_type="LetterheadVersion",
                            object_id=version.id,
                            business_id=business,
                            asset=label,
                            error=type(exc).__name__,
                        )
                        continue
                    if not exists:
                        report.add(
                            code="letterhead_storage_asset_missing",
                            severity="critical",
                            message="Letterhead database record points to a missing storage object.",
                            object_type="LetterheadVersion",
                            object_id=version.id,
                            business_id=business,
                            asset=label,
                            storage_name=name,
                        )
                if verify_checksums and source_name:
                    try:
                        matches, actual = _verify_source_checksum(version)
                    except Exception as exc:
                        report.add(
                            code="letterhead_checksum_read_failed",
                            severity="critical",
                            message="Letterhead source could not be read for checksum verification.",
                            object_type="LetterheadVersion",
                            object_id=version.id,
                            business_id=business,
                            error=type(exc).__name__,
                        )
                    else:
                        if not matches:
                            report.add(
                                code="letterhead_checksum_mismatch",
                                severity="critical",
                                message="Letterhead source checksum no longer matches the immutable database record.",
                                object_type="LetterheadVersion",
                                object_id=version.id,
                                business_id=business,
                                expected=str(version.checksum or ""),
                                actual=actual,
                            )

    defaults = LetterheadDefault.objects.select_related("profile__current_version", "definition")
    if business_id:
        defaults = defaults.filter(business_id=business_id)
    report.scanned["letterhead_defaults"] = defaults.count()
    for default in defaults.iterator(chunk_size=250):
        profile = default.profile
        if profile.business_id != default.business_id:
            report.add(
                code="letterhead_default_cross_tenant",
                severity="critical",
                message="Letterhead default points to a profile owned by another business.",
                object_type="LetterheadDefault",
                object_id=default.id,
                business_id=default.business_id,
                profile_business_id=str(profile.business_id),
            )
        if not profile.is_active or profile.archived_at is not None:
            report.add(
                code="letterhead_default_profile_inactive",
                severity="critical",
                message="Letterhead default points to an archived or inactive profile.",
                object_type="LetterheadDefault",
                object_id=default.id,
                business_id=default.business_id,
                profile_id=str(profile.id),
            )
        current = getattr(profile, "current_version", None)
        if current is None or current.status != LetterheadVersionStatus.READY:
            report.add(
                code="letterhead_default_not_renderable",
                severity="critical",
                message="Letterhead default does not resolve to a render-ready current version.",
                object_type="LetterheadDefault",
                object_id=default.id,
                business_id=default.business_id,
                profile_id=str(profile.id),
            )

    preferences = DocumentOutputPreference.objects.select_related(
        "document__business", "letterhead_profile", "letterhead_version__profile"
    )
    if business_id:
        preferences = preferences.filter(document__business_id=business_id)
    report.scanned["output_preferences"] = preferences.count()
    for preference in preferences.iterator(chunk_size=250):
        document = preference.document
        business = document.business_id
        profile = preference.letterhead_profile
        version = preference.letterhead_version

        if str(preference.paper_layout) not in VALID_LAYOUTS:
            report.add(
                code="output_layout_unknown",
                severity="critical",
                message="Output preference uses an unsupported paper layout.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
                paper_layout=str(preference.paper_layout),
            )
        if str(preference.letterhead_selection) not in VALID_SELECTIONS:
            report.add(
                code="output_letterhead_selection_unknown",
                severity="critical",
                message="Output preference uses an unsupported letterhead selection mode.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
                letterhead_selection=str(preference.letterhead_selection),
            )
        if str(preference.verification_footer) not in VALID_FOOTERS:
            report.add(
                code="output_verification_footer_unknown",
                severity="critical",
                message="Output preference uses an unsupported verification footer mode.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
                verification_footer=str(preference.verification_footer),
            )
        if str(preference.paper_size) not in VALID_PAPER_SIZES or str(preference.orientation) not in VALID_ORIENTATIONS:
            report.add(
                code="output_paper_geometry_unknown",
                severity="critical",
                message="Output preference uses an unsupported paper size or orientation.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
                paper_size=str(preference.paper_size),
                orientation=str(preference.orientation),
            )

        if preference.paper_layout == PaperLayout.STANDARD and (profile is not None or version is not None):
            report.add(
                code="standard_output_has_letterhead_reference",
                severity="critical",
                message="Standard output unexpectedly pins letterhead data.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
            )
        if preference.paper_layout == PaperLayout.LETTERHEAD and preference.letterhead_selection == "explicit" and profile is None:
            report.add(
                code="explicit_letterhead_output_missing_profile",
                severity="critical",
                message="Explicit Letterhead output does not identify a letterhead profile.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
            )
        if version is not None and profile is None:
            report.add(
                code="output_version_without_profile",
                severity="critical",
                message="Output preference pins a letterhead version without its profile.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
            )
        if version is not None and profile is not None and version.profile_id != profile.id:
            report.add(
                code="output_profile_version_mismatch",
                severity="critical",
                message="Output preference profile/version references do not match.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
                profile_id=str(profile.id),
                version_id=str(version.id),
            )
        if profile is not None and business and profile.business_id != business:
            report.add(
                code="output_letterhead_cross_tenant",
                severity="critical",
                message="Document output preference points to another business's letterhead.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
                profile_business_id=str(profile.business_id),
            )
        if preference.paper_layout == PaperLayout.LETTERHEAD and version is not None:
            if str(preference.paper_size) != str(version.paper_size) or str(preference.orientation) != str(version.orientation):
                report.add(
                    code="output_letterhead_paper_mismatch",
                    severity="critical",
                    message="Document output paper geometry does not match the selected letterhead version.",
                    object_type="DocumentOutputPreference",
                    object_id=preference.id,
                    business_id=business,
                    document_id=str(document.id),
                    version_id=str(version.id),
                    output_paper=f"{preference.paper_size}/{preference.orientation}",
                    letterhead_paper=f"{version.paper_size}/{version.orientation}",
                )

        if preference.letterhead_selection == "blank" and (preference.paper_layout != PaperLayout.LETTERHEAD or profile is not None or version is not None):
            report.add(
                code="blank_letterhead_output_has_asset",
                severity="critical",
                message="Blank letterhead paper must reserve space without referencing an uploaded letterhead.",
                object_type="DocumentOutputPreference",
                object_id=preference.id,
                business_id=business,
                document_id=str(document.id),
            )

        if preference.locked_at is not None:
            metadata = preference.metadata if isinstance(preference.metadata, dict) else {}
            expected_pairs = (
                ("frozen_paper_layout", str(preference.paper_layout)),
                ("frozen_letterhead_selection", str(preference.letterhead_selection)),
                ("frozen_verification_footer", str(preference.verification_footer)),
                ("frozen_letterhead_profile_id", str(preference.letterhead_profile_id) if preference.letterhead_profile_id else None),
                ("frozen_letterhead_version_id", str(preference.letterhead_version_id) if preference.letterhead_version_id else None),
            )
            for key, expected in expected_pairs:
                if key in metadata and (str(metadata.get(key)) if metadata.get(key) is not None else None) != expected:
                    report.add(
                        code="output_freeze_metadata_mismatch",
                        severity="critical",
                        message="Frozen output metadata disagrees with the typed immutable output preference.",
                        object_type="DocumentOutputPreference",
                        object_id=preference.id,
                        business_id=business,
                        document_id=str(document.id),
                        metadata_key=key,
                        metadata_value=metadata.get(key),
                        typed_value=expected,
                    )
            if not metadata.get("output_freeze_authority"):
                report.add(
                    code="output_freeze_authority_missing",
                    severity="warning",
                    message="Frozen output preference has no recorded freeze authority metadata.",
                    object_type="DocumentOutputPreference",
                    object_id=preference.id,
                    business_id=business,
                    document_id=str(document.id),
                )

        if preference.locked_at is not None and preference.paper_layout == PaperLayout.LETTERHEAD and preference.letterhead_selection != "blank":
            if version is None:
                report.add(
                    code="locked_letterhead_output_missing_version",
                    severity="critical",
                    message="Frozen letterhead output does not pin an immutable letterhead version.",
                    object_type="DocumentOutputPreference",
                    object_id=preference.id,
                    business_id=business,
                    document_id=str(document.id),
                )
            elif version.status != LetterheadVersionStatus.READY:
                report.add(
                    code="locked_letterhead_version_not_ready",
                    severity="critical",
                    message="Frozen output pins a letterhead version that is not render-ready.",
                    object_type="DocumentOutputPreference",
                    object_id=preference.id,
                    business_id=business,
                    document_id=str(document.id),
                    version_id=str(version.id),
                )

    locked_statuses = [str(value) for value in DocumentStatus.content_locking_statuses()]
    locked_documents = Document.objects.filter(status__in=locked_statuses)
    if business_id:
        locked_documents = locked_documents.filter(business_id=business_id)
    report.scanned["content_locked_documents"] = locked_documents.count()
    for document in locked_documents.select_related("output_preference").iterator(chunk_size=250):
        try:
            preference = document.output_preference
        except DocumentOutputPreference.DoesNotExist:
            preference = None
        if preference is None:
            report.add(
                code="locked_document_missing_output_preference",
                severity="critical",
                message="Issued/content-locked document has no durable output preference.",
                object_type="Document",
                object_id=document.id,
                business_id=document.business_id,
            )
            continue
        if preference.locked_at is None:
            metadata = preference.metadata if isinstance(preference.metadata, dict) else {}
            if metadata.get("output_freeze_backfill_required"):
                report.add(
                    code="legacy_output_freeze_requires_review",
                    severity="warning",
                    message="Historical letterhead output could not be frozen automatically and requires operator review.",
                    object_type="Document",
                    object_id=document.id,
                    business_id=document.business_id,
                    output_preference_id=str(preference.id),
                )
            else:
                report.add(
                    code="locked_document_output_not_frozen",
                    severity="critical",
                    message="Issued/content-locked document output preference is not frozen.",
                    object_type="Document",
                    object_id=document.id,
                    business_id=document.business_id,
                    output_preference_id=str(preference.id),
                )

    attachments = DocumentAttachment.objects.select_related("document")
    if business_id:
        attachments = attachments.filter(document__business_id=business_id)
    report.scanned["document_attachments"] = attachments.count()
    for attachment in attachments.filter(recipient_download_enabled=True).iterator(chunk_size=250):
        if not attachment.is_public_verification_visible:
            report.add(
                code="recipient_attachment_not_publicly_listed",
                severity="critical",
                message="Recipient-downloadable attachment is hidden from verification metadata.",
                object_type="DocumentAttachment",
                object_id=attachment.id,
                business_id=attachment.document.business_id,
                document_id=str(attachment.document_id),
            )

    artifacts = DocumentArtifact.objects.select_related("document", "document__output_preference")
    if business_id:
        artifacts = artifacts.filter(document__business_id=business_id)
    report.scanned["document_artifacts"] = artifacts.count()
    current_artifact_ids = (
        Document.objects.exclude(current_artifact_id__isnull=True)
        .filter(**({"business_id": business_id} if business_id else {}))
        .values_list("current_artifact_id", flat=True)
    )
    for artifact in artifacts.filter(id__in=current_artifact_ids).iterator(chunk_size=250):
        metadata = artifact.metadata if isinstance(artifact.metadata, dict) else {}
        if metadata.get("recipient_attachment_state_stale") is True:
            report.add(
                code="current_pdf_artifact_marked_stale",
                severity="critical",
                message="Document current_artifact points to a recipient-attachment-stale PDF.",
                object_type="DocumentArtifact",
                object_id=artifact.id,
                business_id=artifact.document.business_id,
                document_id=str(artifact.document_id),
            )

    # Historical artifacts are immutable evidence and may no longer be the
    # document's current artifact. Audit the entire historical set, not only the
    # current pointer, so retention/re-download defects cannot hide in history.
    for artifact in artifacts.filter(metadata__historical_artifact=True).iterator(chunk_size=250):
        metadata = artifact.metadata if isinstance(artifact.metadata, dict) else {}
        snapshot = metadata.get("output_snapshot")
        if not isinstance(snapshot, dict) or not snapshot.get("locked_at"):
            report.add(
                code="historical_artifact_missing_output_snapshot",
                severity="critical",
                message="Historical artifact is missing its frozen output snapshot.",
                object_type="DocumentArtifact",
                object_id=artifact.id,
                business_id=artifact.document.business_id,
                document_id=str(artifact.document_id),
            )
            continue

        try:
            preference = artifact.document.output_preference
        except DocumentOutputPreference.DoesNotExist:
            preference = None
        if preference is not None and preference.locked_at is not None:
            comparisons = {
                "paper_layout": str(preference.paper_layout),
                "verification_footer": str(preference.verification_footer),
                "paper_size": str(preference.paper_size),
                "orientation": str(preference.orientation),
                "letterhead_profile_id": str(preference.letterhead_profile_id) if preference.letterhead_profile_id else None,
                "letterhead_version_id": str(preference.letterhead_version_id) if preference.letterhead_version_id else None,
            }
            if preference.letterhead_selection == "blank" or "letterhead_selection" in snapshot:
                comparisons["letterhead_selection"] = str(preference.letterhead_selection)
            for key, expected in comparisons.items():
                actual = snapshot.get(key)
                normalized_actual = str(actual) if actual is not None else None
                if normalized_actual != expected:
                    report.add(
                        code="historical_artifact_output_snapshot_mismatch",
                        severity="critical",
                        message="Historical artifact output snapshot disagrees with the document's frozen output preference.",
                        object_type="DocumentArtifact",
                        object_id=artifact.id,
                        business_id=artifact.document.business_id,
                        document_id=str(artifact.document_id),
                        snapshot_key=key,
                        snapshot_value=actual,
                        frozen_value=expected,
                    )

    return report
