from __future__ import annotations

from django.db import models


# =========================================================
# DOCUMENT STATUS
# =========================================================

class DocumentStatus(models.TextChoices):
    # Early working state
    DRAFT = "draft", "Draft"

    # Internal review / approval workflow
    PENDING_APPROVAL = "pending_approval", "Pending Approval"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"

    # Business lifecycle
    ISSUED = "issued", "Issued"
    SENT = "sent", "Sent"
    ACCEPTED = "accepted", "Accepted"
    PARTIALLY_FULFILLED = "partially_fulfilled", "Partially Fulfilled"
    FULFILLED = "fulfilled", "Fulfilled"
    PARTIALLY_PAID = "partially_paid", "Partially Paid"
    PAID = "paid", "Paid"

    # Special document outcomes
    APPLIED = "applied", "Applied"
    CANCELLED = "cancelled", "Cancelled"
    VOID = "void", "Void"
    EXPIRED = "expired", "Expired"
    ARCHIVED = "archived", "Archived"

    @classmethod
    def values(cls) -> set[str]:
        return {choice.value for choice in cls}

    @classmethod
    def labels_map(cls) -> dict[str, str]:
        return {choice.value: str(choice.label) for choice in cls}

    @classmethod
    def is_valid(cls, value: str | None) -> bool:
        return str(value or "").strip() in cls.values

    @classmethod
    def review_statuses(cls) -> set[str]:
        return {
            cls.PENDING_APPROVAL,
            cls.APPROVED,
            cls.REJECTED,
        }

    @classmethod
    def fulfillment_statuses(cls) -> set[str]:
        return {
            cls.PARTIALLY_FULFILLED,
            cls.FULFILLED,
        }

    @classmethod
    def payment_statuses(cls) -> set[str]:
        return {
            cls.PARTIALLY_PAID,
            cls.PAID,
        }

    @classmethod
    def finalizing_statuses(cls) -> set[str]:
        return {
            cls.PAID,
            cls.FULFILLED,
            cls.APPLIED,
        }

    @classmethod
    def content_locking_statuses(cls) -> set[str]:
        return {
            cls.ISSUED,
            cls.SENT,
            cls.ACCEPTED,
            cls.PARTIALLY_FULFILLED,
            cls.FULFILLED,
            cls.PARTIALLY_PAID,
            cls.PAID,
            cls.APPLIED,
            cls.CANCELLED,
            cls.VOID,
            cls.EXPIRED,
            cls.ARCHIVED,
        }

    @classmethod
    def terminal_statuses(cls) -> set[str]:
        return {
            cls.PAID,
            cls.APPLIED,
            cls.CANCELLED,
            cls.VOID,
            cls.EXPIRED,
            cls.ARCHIVED,
        }

    @classmethod
    def can_edit_content(cls, status: str | None) -> bool:
        normalized = str(status or "").strip()
        return normalized in cls.values and normalized not in cls.content_locking_statuses()

    @classmethod
    def is_terminal(cls, status: str | None) -> bool:
        return str(status or "").strip() in cls.terminal_statuses()

    @classmethod
    def locks_document(cls, status: str | None) -> bool:
        return str(status or "").strip() in cls.content_locking_statuses()



# =========================================================
# DOCUMENT MODE / COMPLIANCE BOUNDARY
# =========================================================

class DocumentMode(models.TextChoices):
    GENERAL = "general", "General Document"
    ZATCA_PHASE2_SANDBOX = "zatca_phase2_sandbox", "ZATCA Phase 2 Sandbox"
    ZATCA_PHASE2_PRODUCTION = "zatca_phase2_production", "ZATCA Phase 2 Production"

    @classmethod
    def values(cls) -> set[str]:
        return {choice.value for choice in cls}

    @classmethod
    def is_zatca_phase2(cls, value: str | None) -> bool:
        return str(value or "").strip() in {
            cls.ZATCA_PHASE2_SANDBOX,
            cls.ZATCA_PHASE2_PRODUCTION,
        }

    @classmethod
    def is_production(cls, value: str | None) -> bool:
        return str(value or "").strip() == cls.ZATCA_PHASE2_PRODUCTION

    @classmethod
    def is_sandbox(cls, value: str | None) -> bool:
        return str(value or "").strip() == cls.ZATCA_PHASE2_SANDBOX

# =========================================================
# GENERATION RUN STATUS
# =========================================================

class GenerationRunStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    VALIDATING = "validating", "Validating"
    PROCESSING = "processing", "Processing"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"

    @classmethod
    def values(cls) -> set[str]:
        return {choice.value for choice in cls}

    @classmethod
    def terminal_statuses(cls) -> set[str]:
        return {
            cls.SUCCEEDED,
            cls.FAILED,
        }

    @classmethod
    def in_progress_statuses(cls) -> set[str]:
        return {
            cls.PENDING,
            cls.VALIDATING,
            cls.PROCESSING,
        }

    @classmethod
    def is_terminal(cls, value: str | None) -> bool:
        return str(value or "").strip() in cls.terminal_statuses()


# =========================================================
# OUTPUT FORMATS
# =========================================================

class OutputFormat(models.TextChoices):
    PDF = "pdf", "PDF"
    DOCX = "docx", "DOCX"

    @classmethod
    def values(cls) -> set[str]:
        return {choice.value for choice in cls}

    @classmethod
    def default(cls) -> str:
        return cls.PDF

    @classmethod
    def is_valid(cls, value: str | None) -> bool:
        return str(value or "").strip().lower() in cls.values


# =========================================================
# DOCUMENT OUTPUT / LETTERHEAD
# =========================================================

class PaperLayout(models.TextChoices):
    STANDARD = "standard", "Standard"
    LETTERHEAD = "letterhead", "Letterhead"


class VerificationFooterMode(models.TextChoices):
    FULL = "full", "Full"
    MINIMAL = "minimal", "Minimal"


class PaperSize(models.TextChoices):
    A4 = "a4", "A4"
    LETTER = "letter", "US Letter"
    LEGAL = "legal", "US Legal"


class PaperOrientation(models.TextChoices):
    PORTRAIT = "portrait", "Portrait"
    LANDSCAPE = "landscape", "Landscape"


class LetterheadSelectionMode(models.TextChoices):
    AUTO = "auto", "Use business/document default"
    EXPLICIT = "explicit", "Explicit letterhead"
    BLANK = "blank", "Blank letterhead paper"


class LetterheadPageMode(models.TextChoices):
    SINGLE = "single", "Same stationery on every page"
    FIRST_CONTINUATION = "first_continuation", "First page and continuation page"


class LetterheadVersionStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PROCESSING = "processing", "Processing"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


# =========================================================
# DOCUMENT RELATION TYPES
# =========================================================

class DocumentRelationType(models.TextChoices):
    # Generic
    REFERENCES = "references", "References"
    DERIVED_FROM = "derived_from", "Derived From"
    CONVERTED_FROM = "converted_from", "Converted From"
    GENERATED_FROM = "generated_from", "Generated From"
    REPLACES = "replaces", "Replaces"

    # Business workflow
    SUPPORTS = "supports", "Supports"
    FULFILLS = "fulfills", "Fulfills"
    PARTIALLY_FULFILLS = "partially_fulfills", "Partially Fulfills"

    # Financial / settlement
    SETTLES = "settles", "Settles"
    PARTIALLY_SETTLES = "partially_settles", "Partially Settles"
    CREDITS = "credits", "Credits"
    DEBITS = "debits", "Debits"
    ADJUSTS = "adjusts", "Adjusts"

    # Contract / upstream-downstream linking
    ATTACHED_TO = "attached_to", "Attached To"

    @classmethod
    def values(cls) -> set[str]:
        return {choice.value for choice in cls}

    @classmethod
    def generic_types(cls) -> set[str]:
        return {
            cls.REFERENCES,
            cls.DERIVED_FROM,
            cls.CONVERTED_FROM,
            cls.GENERATED_FROM,
            cls.REPLACES,
            cls.ATTACHED_TO,
        }

    @classmethod
    def workflow_types(cls) -> set[str]:
        return {
            cls.SUPPORTS,
            cls.FULFILLS,
            cls.PARTIALLY_FULFILLS,
        }

    @classmethod
    def financial_types(cls) -> set[str]:
        return {
            cls.SETTLES,
            cls.PARTIALLY_SETTLES,
            cls.CREDITS,
            cls.DEBITS,
            cls.ADJUSTS,
        }

    @classmethod
    def is_valid(cls, value: str | None) -> bool:
        return str(value or "").strip() in cls.values


# =========================================================
# MONEY ENTRY TYPES
# =========================================================

class MoneyEntryType(models.TextChoices):
    # Receivable / payable creation
    RECEIVABLE_CREATED = "receivable_created", "Receivable Created"
    PAYABLE_CREATED = "payable_created", "Payable Created"

    # Settlement / movement
    PAYMENT_RECEIVED = "payment_received", "Payment Received"
    PAYMENT_SENT = "payment_sent", "Payment Sent"
    REFUND_PAID = "refund_paid", "Refund Paid"

    # Adjustments
    CREDIT_APPLIED = "credit_applied", "Credit Applied"
    DEBIT_APPLIED = "debit_applied", "Debit Applied"
    ADJUSTMENT = "adjustment", "Adjustment"
    WRITE_OFF = "write_off", "Write Off"

    @classmethod
    def values(cls) -> set[str]:
        return {choice.value for choice in cls}

    @classmethod
    def creation_types(cls) -> set[str]:
        return {
            cls.RECEIVABLE_CREATED,
            cls.PAYABLE_CREATED,
        }

    @classmethod
    def settlement_types(cls) -> set[str]:
        return {
            cls.PAYMENT_RECEIVED,
            cls.PAYMENT_SENT,
            cls.REFUND_PAID,
        }

    @classmethod
    def adjustment_types(cls) -> set[str]:
        return {
            cls.CREDIT_APPLIED,
            cls.DEBIT_APPLIED,
            cls.ADJUSTMENT,
            cls.WRITE_OFF,
        }

    @classmethod
    def is_valid(cls, value: str | None) -> bool:
        return str(value or "").strip() in cls.values


# =========================================================
# MONEY DIRECTION
# =========================================================

class MoneyDirection(models.TextChoices):
    IN = "in", "Money In"
    OUT = "out", "Money Out"

    @classmethod
    def values(cls) -> set[str]:
        return {choice.value for choice in cls}

    @classmethod
    def is_valid(cls, value: str | None) -> bool:
        return str(value or "").strip() in cls.values


# =========================================================
# MONEY ENTRY STATUS
# =========================================================

class MoneyEntryStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    POSTED = "posted", "Posted"
    VOID = "void", "Void"

    @classmethod
    def values(cls) -> set[str]:
        return {choice.value for choice in cls}

    @classmethod
    def terminal_statuses(cls) -> set[str]:
        return {cls.POSTED, cls.VOID}

    @classmethod
    def is_terminal(cls, value: str | None) -> bool:
        return str(value or "").strip() in cls.terminal_statuses()

    @classmethod
    def is_valid(cls, value: str | None) -> bool:
        return str(value or "").strip() in cls.values
