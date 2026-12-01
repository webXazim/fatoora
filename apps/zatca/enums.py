from __future__ import annotations

from django.db import models


class ZatcaPhaseLevel(models.TextChoices):
    PHASE1 = "phase1", "ZATCA E-Invoicing"
    PHASE2 = "phase2", "Phase 2"


class ZatcaInvoiceKind(models.TextChoices):
    INVOICE = "invoice", "Invoice"
    CREDIT_NOTE = "credit_note", "Credit Note"
    DEBIT_NOTE = "debit_note", "Debit Note"


class ZatcaInvoiceProfile(models.TextChoices):
    STANDARD = "standard", "Standard Tax Invoice"
    SIMPLIFIED = "simplified", "Simplified Tax Invoice"


class ZatcaComplianceStatus(models.TextChoices):
    NOT_APPLICABLE = "not_applicable", "Not Applicable"
    DRAFT = "draft", "Draft"
    PHASE1_READY = "phase1_ready", "ZATCA Ready"
    PHASE1_INVALID = "phase1_invalid", "ZATCA Invalid"
    PHASE2_PENDING = "phase2_pending", "Phase 2 Pending"
    PHASE2_SUBMITTED = "phase2_submitted", "Phase 2 Submitted"
    PHASE2_ACCEPTED = "phase2_accepted", "Phase 2 Accepted"
    PHASE2_REJECTED = "phase2_rejected", "Phase 2 Rejected"
    PHASE2_FAILED = "phase2_failed", "Phase 2 Failed"


class ZatcaSubmissionAction(models.TextChoices):
    ONBOARDING = "onboarding", "Onboarding"
    COMPLIANCE_CHECK = "compliance_check", "Compliance Check"
    PRODUCTION_CSID = "production_csid", "Production CSID"
    CLEARANCE = "clearance", "Clearance"
    REPORTING = "reporting", "Reporting"




class ZatcaCredentialStatus(models.TextChoices):
    NOT_ISSUED = "not_issued", "Not Issued"
    ACTIVE = "active", "Active"
    RENEWAL_DUE = "renewal_due", "Renewal Due"
    EXPIRED = "expired", "Expired"
    REVOCATION_PENDING = "revocation_pending", "Revocation Pending"
    REVOKED = "revoked", "Revoked"


class ZatcaCredentialLifecycleAction(models.TextChoices):
    ISSUE = "issue", "Issue"
    RENEW = "renew", "Renew"
    REVOKE = "revoke", "Revoke"
    REPLACEMENT = "replacement", "Replacement"


class ZatcaSubmissionStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PROCESSING = "processing", "Processing"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    REJECTED = "rejected", "Rejected"
    SKIPPED = "skipped", "Skipped"


class ZatcaEnvironment(models.TextChoices):
    SANDBOX = "sandbox", "Sandbox"
    SIMULATION = "simulation", "Simulation"
    PRODUCTION = "production", "Production"


class ZatcaOnboardingStatus(models.TextChoices):
    NOT_STARTED = "not_started", "Not Started"
    IN_PROGRESS = "in_progress", "In Progress"
    ENABLED = "enabled", "Enabled"
    FAILED = "failed", "Failed"


class ZatcaTransportMode(models.TextChoices):
    DISABLED = "disabled", "Disabled"
    LIVE = "live", "Live (Rust runtime)"


class ZatcaSubmissionQueue(models.TextChoices):
    SANDBOX = "sandbox", "Integration Sandbox Queue"
    SIMULATION = "simulation", "Live Simulation Queue"
    PRODUCTION = "production", "Production Queue"


class ZatcaPhase2RuntimeMode(models.TextChoices):
    DEVELOPMENT = "development", "Development"
    PRODUCTION = "production", "Production"
