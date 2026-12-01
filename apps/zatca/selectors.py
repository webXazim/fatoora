from __future__ import annotations

from .enums import ZatcaSubmissionStatus
from .models import (
    ZatcaDocumentRecord,
    ZatcaIntegrationProfile,
    ZatcaSubmissionAttempt,
)


def get_record_for_document(document):
    return (
        ZatcaDocumentRecord.objects
        .select_related("document", "business")
        .filter(document=document)
        .first()
    )


def get_or_none_active_profile(*, business, environment=None):
    queryset = ZatcaIntegrationProfile.objects.filter(
        business=business,
        is_active=True,
    ).order_by("-updated_at", "-created_at")

    if environment:
        queryset = queryset.filter(environment=environment)

    return queryset.first()


def get_latest_submission_attempt(*, record, action=None):
    queryset = (
        ZatcaSubmissionAttempt.objects
        .filter(record=record)
        .order_by("-created_at")
    )
    if action:
        queryset = queryset.filter(action=action)
    return queryset.first()


def get_retryable_attempts():
    return (
        ZatcaSubmissionAttempt.objects
        .filter(status=ZatcaSubmissionStatus.FAILED)
        .order_by("created_at")
    )
