from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.common.models import BaseUUIDModel
from apps.documents.enums import DocumentMode

from .enums import (
    ZatcaComplianceStatus,
    ZatcaCredentialLifecycleAction,
    ZatcaCredentialStatus,
    ZatcaEnvironment,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
    ZatcaOnboardingStatus,
    ZatcaPhaseLevel,
    ZatcaPhase2RuntimeMode,
    ZatcaSubmissionAction,
    ZatcaSubmissionQueue,
    ZatcaSubmissionStatus,
    ZatcaTransportMode,
)


IMMUTABLE_PHASE2_STATUSES = {
    ZatcaComplianceStatus.PHASE2_SUBMITTED,
    ZatcaComplianceStatus.PHASE2_ACCEPTED,
    ZatcaComplianceStatus.PHASE2_REJECTED,
}



def _normalize_text(value: str | None) -> str:
    return str(value or '').strip()


def _normalize_json(value):
    if value in (None, ''):
        return {}
    if not isinstance(value, dict):
        raise ValidationError('Value must be a JSON object.')
    return value


class ZatcaDocumentRecord(BaseUUIDModel):
    business = models.ForeignKey(
        'documents.BusinessAccount',
        on_delete=models.PROTECT,
        related_name='zatca_records',
        null=True,
        blank=True,
    )
    document = models.OneToOneField(
        'documents.Document',
        on_delete=models.CASCADE,
        related_name='zatca_record',
    )
    integration_profile = models.ForeignKey(
        'zatca.ZatcaIntegrationProfile',
        on_delete=models.PROTECT,
        related_name='document_records',
        null=True,
        blank=True,
    )

    invoice_kind = models.CharField(max_length=32, choices=ZatcaInvoiceKind.choices)
    invoice_profile = models.CharField(max_length=32, choices=ZatcaInvoiceProfile.choices)
    phase_level = models.CharField(max_length=16, choices=ZatcaPhaseLevel.choices, default=ZatcaPhaseLevel.PHASE1)
    compliance_status = models.CharField(
        max_length=32,
        choices=ZatcaComplianceStatus.choices,
        default=ZatcaComplianceStatus.DRAFT,
        db_index=True,
    )

    canonical_payload = models.JSONField(default=dict, blank=True)
    validation_errors = models.JSONField(default=dict, blank=True)

    qr_code_base64 = models.TextField(blank=True)
    payload_hash = models.CharField(max_length=128, blank=True)
    xml_hash = models.CharField(max_length=128, blank=True)
    xml_content = models.TextField(blank=True)
    xml_artifact_path = models.CharField(max_length=500, blank=True)
    signed_xml_artifact_path = models.CharField(max_length=500, blank=True)
    submitted_xml_artifact_path = models.CharField(max_length=500, blank=True)
    cleared_xml_content = models.TextField(blank=True)
    cleared_xml_artifact_path = models.CharField(max_length=500, blank=True)
    official_xml_hash = models.CharField(max_length=128, blank=True)

    previous_invoice_hash = models.CharField(max_length=128, blank=True)
    invoice_counter_value = models.PositiveIntegerField(default=0)

    sdk_validation_status = models.CharField(max_length=32, blank=True)
    sdk_validation_message = models.TextField(blank=True)
    sdk_validated_at = models.DateTimeField(null=True, blank=True)

    last_compliance_message = models.TextField(blank=True)
    validated_at = models.DateTimeField(null=True, blank=True)
    phase1_synced_at = models.DateTimeField(null=True, blank=True)
    phase2_synced_at = models.DateTimeField(null=True, blank=True)
    last_submission_reference = models.CharField(max_length=255, blank=True)
    is_immutable = models.BooleanField(default=False)
    locked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-updated_at', '-created_at']
        indexes = [
            models.Index(fields=['business', 'invoice_kind']),
            models.Index(fields=['business', 'invoice_profile']),
            models.Index(fields=['compliance_status']),
            models.Index(fields=['phase_level']),
            models.Index(fields=['business', 'integration_profile']),
            models.Index(fields=['business', 'is_immutable']),
            models.Index(fields=['business', 'invoice_counter_value']),
            models.Index(fields=['business', 'invoice_profile', 'compliance_status', 'updated_at'], name='zatca_scale_prof_status_idx'),
        ]

    def clean(self):
        errors = {}
        if self.business_id and self.document_id:
            document_business_id = getattr(self.document, 'business_id', None)
            if document_business_id and document_business_id != self.business_id:
                errors['business'] = 'Business must match the linked document business.'

        document = getattr(self, 'document', None)
        profile = getattr(self, 'integration_profile', None)
        document_mode = str(getattr(document, 'document_mode', DocumentMode.GENERAL) or DocumentMode.GENERAL).strip() if document is not None else DocumentMode.GENERAL
        if self.phase_level == ZatcaPhaseLevel.PHASE2:
            if document_mode == DocumentMode.GENERAL:
                errors['document'] = 'Phase 2 records require an isolated ZATCA document, not a General document.'
            if profile is not None:
                if profile.environment == ZatcaEnvironment.PRODUCTION and document_mode != DocumentMode.ZATCA_PHASE2_PRODUCTION:
                    errors['integration_profile'] = 'Production profiles require a ZATCA Phase 2 Production document.'
                if profile.environment != ZatcaEnvironment.PRODUCTION and document_mode == DocumentMode.ZATCA_PHASE2_PRODUCTION:
                    errors['integration_profile'] = 'Sandbox/simulation profiles cannot attach to a ZATCA Phase 2 Production document.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.last_compliance_message = _normalize_text(self.last_compliance_message)
        self.last_submission_reference = _normalize_text(self.last_submission_reference)
        self.xml_artifact_path = _normalize_text(self.xml_artifact_path)
        self.signed_xml_artifact_path = _normalize_text(self.signed_xml_artifact_path)
        self.submitted_xml_artifact_path = _normalize_text(self.submitted_xml_artifact_path)
        self.cleared_xml_artifact_path = _normalize_text(self.cleared_xml_artifact_path)
        self.official_xml_hash = _normalize_text(self.official_xml_hash)
        self.previous_invoice_hash = _normalize_text(self.previous_invoice_hash)
        if self.compliance_status in IMMUTABLE_PHASE2_STATUSES:
            self.is_immutable = True
            if self.locked_at is None:
                self.locked_at = timezone.now()
        self.sdk_validation_status = _normalize_text(self.sdk_validation_status)
        self.sdk_validation_message = _normalize_text(self.sdk_validation_message)
        self.canonical_payload = _normalize_json(self.canonical_payload)
        self.validation_errors = _normalize_json(self.validation_errors)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Record: {self.document_id} / {self.compliance_status}'



class ZatcaSavedView(BaseUUIDModel):
    """Per-user, per-business saved query state for Phase 2 operational registers.

    Query execution remains Rust-authoritative.  Django owns this low-frequency
    configuration record so saved filters are durable and never rely on browser
    storage in production.
    """

    RESOURCE_CHOICES = (
        ("e-invoicing", "E-Invoicing"),
        ("compliance-reports", "Compliance Reports"),
        ("submission-queue", "Submission Queue"),
        ("submission-incidents", "Submission Incidents"),
        ("submission-alerts", "Submission Alerts"),
        ("action-center", "Action Center"),
        ("audit-trail", "Audit Trail"),
    )

    business = models.ForeignKey(
        "documents.BusinessAccount",
        on_delete=models.CASCADE,
        related_name="zatca_saved_views",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="zatca_saved_views",
    )
    resource = models.CharField(max_length=40, choices=RESOURCE_CHOICES)
    name = models.CharField(max_length=100)
    normalized_name = models.CharField(max_length=100)
    state = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["resource", "name", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "user", "resource", "normalized_name"],
                name="zatca_saved_view_name_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "user", "resource"], name="zatca_saved_view_owner_idx"),
        ]

    def clean(self):
        self.name = " ".join(str(self.name or "").strip().split())
        self.normalized_name = self.name.casefold()
        if not self.name:
            raise ValidationError({"name": "Saved view name is required."})
        if self.resource not in {value for value, _label in self.RESOURCE_CHOICES}:
            raise ValidationError({"resource": "Unsupported Phase 2 saved-view resource."})
        if not isinstance(self.state, dict):
            raise ValidationError({"state": "Saved view state must be an object."})

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"ZATCA Saved View: {self.business_id} / {self.user_id} / {self.resource} / {self.name}"


class ZatcaDocumentSnapshot(BaseUUIDModel):
    """Immutable business-content snapshot used by Phase 2 XML/signing/submission.

    General Documents can remain editable. A ZATCA Phase 2 document must use this
    frozen snapshot so later changes to the source General document, parties, or
    mutable payload cannot silently alter the official XML/evidence chain.
    """

    business = models.ForeignKey(
        'documents.BusinessAccount',
        on_delete=models.PROTECT,
        related_name='zatca_document_snapshots',
    )
    document = models.OneToOneField(
        'documents.Document',
        on_delete=models.PROTECT,
        related_name='zatca_snapshot',
    )
    source_document = models.ForeignKey(
        'documents.Document',
        on_delete=models.PROTECT,
        related_name='zatca_phase2_snapshots',
        null=True,
        blank=True,
    )
    integration_profile = models.ForeignKey(
        'zatca.ZatcaIntegrationProfile',
        on_delete=models.PROTECT,
        related_name='document_snapshots',
        null=True,
        blank=True,
    )
    frozen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='zatca_document_snapshots_frozen',
        null=True,
        blank=True,
    )

    environment = models.CharField(max_length=16, choices=ZatcaEnvironment.choices, db_index=True)
    document_mode = models.CharField(max_length=32, choices=DocumentMode.choices, db_index=True)
    invoice_kind = models.CharField(max_length=32, choices=ZatcaInvoiceKind.choices)
    invoice_profile = models.CharField(max_length=32, choices=ZatcaInvoiceProfile.choices)
    snapshot_version = models.PositiveSmallIntegerField(default=1)

    frozen_document_number = models.CharField(max_length=100, blank=True, db_index=True)
    frozen_source_document_number = models.CharField(max_length=100, blank=True)
    frozen_title = models.CharField(max_length=255, blank=True)
    frozen_issue_date = models.DateField(null=True, blank=True)
    frozen_currency = models.CharField(max_length=3, default='SAR')

    frozen_input_payload = models.JSONField(default=dict, blank=True)
    frozen_normalized_payload = models.JSONField(default=dict, blank=True)
    frozen_computed_snapshot = models.JSONField(default=dict, blank=True)
    frozen_metadata = models.JSONField(default=dict, blank=True)
    frozen_seller = models.JSONField(default=dict, blank=True)
    frozen_buyer = models.JSONField(default=dict, blank=True)
    frozen_lines = models.JSONField(default=dict, blank=True)
    frozen_totals = models.JSONField(default=dict, blank=True)
    frozen_canonical_payload = models.JSONField(default=dict, blank=True)

    source_payload_hash = models.CharField(max_length=128, blank=True)
    canonical_payload_hash = models.CharField(max_length=128, blank=True)
    snapshot_hash = models.CharField(max_length=128, blank=True)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    frozen_at = models.DateTimeField(null=True, blank=True)
    is_locked = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-frozen_at', '-created_at']
        verbose_name = 'ZATCA document snapshot'
        verbose_name_plural = 'ZATCA document snapshots'
        indexes = [
            models.Index(fields=['business', 'environment']),
            models.Index(fields=['business', 'document_mode']),
            models.Index(fields=['business', 'invoice_profile']),
            models.Index(fields=['frozen_document_number']),
            models.Index(fields=['snapshot_hash']),
        ]

    def clean(self):
        errors = {}
        document = getattr(self, 'document', None)
        profile = getattr(self, 'integration_profile', None)
        if self.business_id and document is not None and getattr(document, 'business_id', None) != self.business_id:
            errors['business'] = 'Snapshot business must match the ZATCA document business.'
        if self.business_id and self.source_document_id and getattr(self.source_document, 'business_id', None) != self.business_id:
            errors['source_document'] = 'Snapshot source document must belong to the same business.'
        if document is not None:
            doc_mode = str(getattr(document, 'document_mode', DocumentMode.GENERAL) or DocumentMode.GENERAL).strip()
            if doc_mode == DocumentMode.GENERAL:
                errors['document'] = 'A Phase 2 snapshot cannot be attached to a General document.'
            if self.document_mode and doc_mode != self.document_mode:
                errors['document_mode'] = 'Snapshot document mode must match the linked document mode.'
        if profile is not None:
            if getattr(profile, 'business_id', None) != self.business_id:
                errors['integration_profile'] = 'Snapshot profile must belong to the same business.'
            if self.environment and getattr(profile, 'environment', None) != self.environment:
                errors['environment'] = 'Snapshot environment must match the selected integration profile.'
            if profile.environment == ZatcaEnvironment.PRODUCTION and self.document_mode != DocumentMode.ZATCA_PHASE2_PRODUCTION:
                errors['document_mode'] = 'Production snapshots require a ZATCA Phase 2 Production document.'
            if profile.environment != ZatcaEnvironment.PRODUCTION and self.document_mode == DocumentMode.ZATCA_PHASE2_PRODUCTION:
                errors['document_mode'] = 'Sandbox/simulation snapshots cannot use a production document mode.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.environment = _normalize_text(self.environment) or ZatcaEnvironment.SANDBOX
        self.document_mode = _normalize_text(self.document_mode) or DocumentMode.ZATCA_PHASE2_SANDBOX
        self.invoice_kind = _normalize_text(self.invoice_kind) or ZatcaInvoiceKind.INVOICE
        self.invoice_profile = _normalize_text(self.invoice_profile) or ZatcaInvoiceProfile.STANDARD
        self.frozen_document_number = _normalize_text(self.frozen_document_number)
        self.frozen_source_document_number = _normalize_text(self.frozen_source_document_number)
        self.frozen_title = _normalize_text(self.frozen_title)
        self.frozen_currency = _normalize_text(self.frozen_currency).upper()[:3] or 'SAR'
        self.frozen_input_payload = _normalize_json(self.frozen_input_payload)
        self.frozen_normalized_payload = _normalize_json(self.frozen_normalized_payload)
        self.frozen_computed_snapshot = _normalize_json(self.frozen_computed_snapshot)
        self.frozen_metadata = _normalize_json(self.frozen_metadata)
        self.frozen_seller = _normalize_json(self.frozen_seller)
        self.frozen_buyer = _normalize_json(self.frozen_buyer)
        self.frozen_lines = _normalize_json(self.frozen_lines)
        self.frozen_totals = _normalize_json(self.frozen_totals)
        self.frozen_canonical_payload = _normalize_json(self.frozen_canonical_payload)
        self.source_payload_hash = _normalize_text(self.source_payload_hash)
        self.canonical_payload_hash = _normalize_text(self.canonical_payload_hash)
        self.snapshot_hash = _normalize_text(self.snapshot_hash)
        self.notes = _normalize_text(self.notes)
        self.is_locked = True
        if self.frozen_at is None:
            self.frozen_at = timezone.now()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Snapshot: {self.document_id} / {self.environment} / {self.snapshot_hash[:12]}'


class ZatcaIssuingBranch(BaseUUIDModel):
    """Stable Phase 2 issuing-branch identity.

    The branch is mutable only while unused. Once an EGS starts onboarding or legal
    evidence exists, legal identity is preserved and callers must create a replacement
    branch/EGS instead of rewriting historical seller context.
    """

    STATUS_ACTIVE = "active"
    STATUS_INACTIVE = "inactive"
    STATUS_RETIRED = "retired"
    STATUS_CHOICES = (
        (STATUS_ACTIVE, "Active"),
        (STATUS_INACTIVE, "Inactive"),
        (STATUS_RETIRED, "Retired"),
    )

    business = models.ForeignKey(
        'documents.BusinessAccount', on_delete=models.PROTECT, related_name='zatca_issuing_branches'
    )
    code = models.CharField(max_length=64)
    normalized_code = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    address_line1 = models.CharField(max_length=255, blank=True)
    address_line2 = models.CharField(max_length=255, blank=True)
    building_number = models.CharField(max_length=64, blank=True)
    district = models.CharField(max_length=128, blank=True)
    city = models.CharField(max_length=128, blank=True)
    postal_code = models.CharField(max_length=32, blank=True)
    country_code = models.CharField(max_length=2, default='SA')
    seller_id_type = models.CharField(max_length=32, blank=True)
    seller_id = models.CharField(max_length=128, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE, db_index=True)
    is_default = models.BooleanField(default=False)
    revision = models.PositiveBigIntegerField(default=1)
    retired_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-is_default', 'name', 'code']
        constraints = [
            models.UniqueConstraint(fields=['business', 'normalized_code'], name='zatca_branch_code_business_uq'),
            models.UniqueConstraint(
                fields=['business'], condition=Q(is_default=True, status='active'), name='zatca_branch_one_active_default_uq'
            ),
        ]
        indexes = [
            models.Index(fields=['business', 'status'], name='zatca_branch_biz_status_ix'),
            models.Index(fields=['business', 'is_default'], name='zatca_branch_biz_default_ix'),
        ]

    def clean(self):
        self.code = _normalize_text(self.code)
        self.normalized_code = self.code.casefold()
        self.name = _normalize_text(self.name)
        self.country_code = (_normalize_text(self.country_code) or 'SA').upper()
        if not self.code:
            raise ValidationError({'code': 'Issuing branch code is required.'})
        if not self.name:
            raise ValidationError({'name': 'Issuing branch name is required.'})
        if self.status == self.STATUS_RETIRED and self.is_default:
            raise ValidationError({'is_default': 'A retired issuing branch cannot remain the active default.'})
        if len(self.country_code) != 2:
            raise ValidationError({'country_code': 'Country code must use ISO alpha-2 format.'})

    def save(self, *args, **kwargs):
        self.clean()
        if self.status == self.STATUS_RETIRED:
            self.is_default = False
            if self.retired_at is None:
                self.retired_at = timezone.now()
        elif self.retired_at is not None:
            self.retired_at = None
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Branch: {self.business_id} / {self.code} / {self.name}'


class ZatcaIntegrationProfile(BaseUUIDModel):
    business = models.ForeignKey(
        'documents.BusinessAccount',
        on_delete=models.CASCADE,
        related_name='zatca_integration_profiles',
    )
    issuing_branch = models.ForeignKey(
        'zatca.ZatcaIssuingBranch', on_delete=models.PROTECT, related_name='integration_profiles', null=True, blank=True,
    )
    environment = models.CharField(max_length=16, choices=ZatcaEnvironment.choices, default=ZatcaEnvironment.SANDBOX)
    transport_mode = models.CharField(max_length=16, choices=ZatcaTransportMode.choices, default=ZatcaTransportMode.DISABLED)
    onboarding_status = models.CharField(max_length=16, choices=ZatcaOnboardingStatus.choices, default=ZatcaOnboardingStatus.NOT_STARTED)

    solution_name = models.CharField(max_length=255, blank=True)
    device_id = models.CharField(max_length=255, blank=True)
    csid_reference = models.CharField(max_length=255, blank=True)
    secret_reference = models.CharField(max_length=255, blank=True)
    production_csid_reference = models.CharField(max_length=255, blank=True)
    production_secret_reference = models.CharField(max_length=255, blank=True)
    production_certificate_reference = models.CharField(max_length=255, blank=True)
    certificate_reference = models.CharField(max_length=255, blank=True)
    private_key_reference = models.CharField(max_length=255, blank=True)
    private_key_password_reference = models.CharField(max_length=255, blank=True)
    csr_reference = models.CharField(max_length=255, blank=True)

    certificate_serial_number = models.CharField(max_length=255, blank=True)
    certificate_issued_at = models.DateTimeField(null=True, blank=True)
    certificate_expires_at = models.DateTimeField(null=True, blank=True)
    production_credential_status = models.CharField(max_length=24, choices=ZatcaCredentialStatus.choices, default=ZatcaCredentialStatus.NOT_ISSUED, db_index=True)
    credential_generation = models.PositiveIntegerField(default=0)
    credential_rotated_at = models.DateTimeField(null=True, blank=True)
    credential_revoked_at = models.DateTimeField(null=True, blank=True)
    replaces_profile = models.ForeignKey(
        'self', on_delete=models.PROTECT, related_name='replacement_profiles', null=True, blank=True,
    )

    phase2_enabled = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    metadata = models.JSONField(default=dict, blank=True)
    last_error = models.TextField(blank=True)
    onboarded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-is_active', '-updated_at', '-created_at']
        indexes = [
            models.Index(fields=['business', 'environment']),
            models.Index(fields=['transport_mode']),
            models.Index(fields=['onboarding_status']),
            models.Index(fields=['is_active']),
        ]
        constraints = []

    def clean(self):
        super().clean()
        if self.issuing_branch_id and self.issuing_branch and self.issuing_branch.business_id != self.business_id:
            raise ValidationError({'issuing_branch': 'The issuing branch must belong to the same business as the EGS profile.'})
        if self.issuing_branch_id and self.issuing_branch and self.issuing_branch.status == ZatcaIssuingBranch.STATUS_RETIRED:
            raise ValidationError({'issuing_branch': 'A retired issuing branch cannot receive a new or changed EGS binding.'})
        if self.pk:
            prior = type(self).objects.filter(pk=self.pk).values('issuing_branch_id', 'device_id', 'business_id', 'environment').first()
            identity_changed = bool(prior and (prior.get('issuing_branch_id') != self.issuing_branch_id or prior.get('device_id') != self.device_id or prior.get('business_id') != self.business_id or prior.get('environment') != self.environment))
            if identity_changed:
                has_history = (
                    str(self.onboarding_status or '').lower() not in {'', 'not_started'}
                    or int(self.credential_generation or 0) > 0
                    or type(self).objects.filter(pk=self.pk, document_records__isnull=False).exists()
                    or type(self).objects.filter(pk=self.pk, egs_sequence__isnull=False).exists()
                )
                if has_history:
                    raise ValidationError({'issuing_branch': 'EGS legal identity is locked after onboarding, credentials, sequence, or Phase 2 document history begins. Create a replacement profile instead.'})
        if self.replaces_profile_id:
            if self.replaces_profile_id == self.pk:
                raise ValidationError({'replaces_profile': 'A ZATCA EGS profile cannot replace itself.'})
            if self.replaces_profile and self.replaces_profile.business_id != self.business_id:
                raise ValidationError({'replaces_profile': 'Replacement EGS profiles must belong to the same business.'})
            if self.replaces_profile and self.replaces_profile.environment != self.environment:
                raise ValidationError({'replaces_profile': 'Replacement EGS profiles must remain in the same ZATCA environment.'})

    def save(self, *args, **kwargs):
        for field in (
            'solution_name', 'device_id', 'csid_reference', 'secret_reference', 'certificate_reference',
            'production_csid_reference', 'production_secret_reference', 'production_certificate_reference',
            'private_key_reference', 'private_key_password_reference', 'csr_reference',
            'certificate_serial_number', 'last_error',
        ):
            setattr(self, field, _normalize_text(getattr(self, field, '')))
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Profile: {self.business_id} / {self.environment}'


class ZatcaExternalIntegration(BaseUUIDModel):
    """Application-level external client authority for Phase 2 ingress.

    The raw SaaS client secret, webhook destination and webhook signing secret are
    never stored in PostgreSQL.  Rust stores them encrypted in the existing
    local secret store and retains only opaque references/fingerprints here.
    """

    KIND_POS = "pos"
    KIND_ERP = "erp"
    KIND_ECOMMERCE = "ecommerce"
    KIND_CUSTOM_API = "custom_api"
    KIND_CHOICES = (
        (KIND_POS, "POS"),
        (KIND_ERP, "ERP"),
        (KIND_ECOMMERCE, "E-commerce"),
        (KIND_CUSTOM_API, "Custom API"),
    )

    STATUS_DRAFT = "draft"
    STATUS_ACTIVE = "active"
    STATUS_DEGRADED = "degraded"
    STATUS_PAUSED = "paused"
    STATUS_REVOKED = "revoked"
    STATUS_CHOICES = (
        (STATUS_DRAFT, "Draft"),
        (STATUS_ACTIVE, "Active"),
        (STATUS_DEGRADED, "Degraded"),
        (STATUS_PAUSED, "Paused"),
        (STATUS_REVOKED, "Revoked"),
    )

    AUTH_SIGNED_API_KEY = "signed_api_key"
    AUTH_CLIENT_CREDENTIALS = "client_credentials"
    AUTH_CHOICES = (
        (AUTH_SIGNED_API_KEY, "Signed API key"),
        (AUTH_CLIENT_CREDENTIALS, "OAuth 2.0 client credentials"),
    )

    business = models.ForeignKey(
        "documents.BusinessAccount", on_delete=models.CASCADE, related_name="zatca_external_integrations"
    )
    allowed_branch = models.ForeignKey(
        "zatca.ZatcaIssuingBranch", on_delete=models.PROTECT, related_name="external_integrations"
    )
    allowed_egs = models.ForeignKey(
        "zatca.ZatcaIntegrationProfile", on_delete=models.PROTECT,
        related_name="external_integrations", null=True, blank=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="zatca_external_integrations_created",
    )

    name = models.CharField(max_length=120)
    normalized_name = models.CharField(max_length=120)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    source_system = models.CharField(max_length=160)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT, db_index=True)
    auth_mode = models.CharField(max_length=32, choices=AUTH_CHOICES, default=AUTH_SIGNED_API_KEY)

    client_id = models.CharField(max_length=96, unique=True, db_index=True)
    credential_secret_reference = models.CharField(max_length=500, blank=True)
    credential_fingerprint = models.CharField(max_length=64, blank=True)
    credential_generation = models.PositiveIntegerField(default=1)
    credential_rotated_at = models.DateTimeField(null=True, blank=True)

    idempotency_required = models.BooleanField(default=True)
    webhook_enabled = models.BooleanField(default=False)
    webhook_url_reference = models.CharField(max_length=500, blank=True)
    webhook_destination_masked = models.CharField(max_length=300, blank=True)
    webhook_secret_reference = models.CharField(max_length=500, blank=True)
    webhook_secret_fingerprint = models.CharField(max_length=64, blank=True)

    revision = models.PositiveBigIntegerField(default=1)
    last_inbound_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_failure_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-status", "name", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "normalized_name"], name="zatca_extint_business_name_uq"
            ),
        ]
        indexes = [
            models.Index(fields=["business", "status"], name="zatca_extint_biz_status_ix"),
            models.Index(fields=["business", "allowed_branch"], name="zatca_extint_biz_branch_ix"),
            models.Index(fields=["business", "allowed_egs"], name="zatca_extint_business_egs_idx"),
        ]

    def clean(self):
        super().clean()
        self.name = " ".join(str(self.name or "").strip().split())
        self.normalized_name = self.name.casefold()
        self.source_system = " ".join(str(self.source_system or "").strip().split())
        if not self.name:
            raise ValidationError({"name": "Integration name is required."})
        if not self.source_system:
            raise ValidationError({"source_system": "Source system is required."})
        if self.allowed_branch_id and self.allowed_branch.business_id != self.business_id:
            raise ValidationError({"allowed_branch": "Integration branch must belong to the same business."})
        if self.allowed_branch_id and self.allowed_branch.status != ZatcaIssuingBranch.STATUS_ACTIVE:
            raise ValidationError({"allowed_branch": "External ingress requires an active issuing branch."})
        if self.allowed_egs_id:
            if self.allowed_egs.business_id != self.business_id:
                raise ValidationError({"allowed_egs": "Integration EGS must belong to the same business."})
            if self.allowed_egs.issuing_branch_id != self.allowed_branch_id:
                raise ValidationError({"allowed_egs": "Integration EGS must belong to the allowed branch."})
        if self.status == self.STATUS_REVOKED and not self.revoked_at:
            self.revoked_at = timezone.now()
        if self.status != self.STATUS_REVOKED and self.revoked_at:
            raise ValidationError({"status": "A revoked external integration is terminal; create a replacement client."})
        if not self.client_id:
            raise ValidationError({"client_id": "Client id is required and must be generated by the Rust API."})
        if not self.idempotency_required:
            raise ValidationError({"idempotency_required": "Phase 2 external invoice ingress requires idempotency."})

    def save(self, *args, **kwargs):
        self.clean()
        self.metadata = _normalize_json(self.metadata)
        for field in (
            "client_id", "credential_secret_reference", "credential_fingerprint", "webhook_url_reference",
            "webhook_destination_masked", "webhook_secret_reference", "webhook_secret_fingerprint",
        ):
            setattr(self, field, _normalize_text(getattr(self, field, "")))
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"ZATCA External Integration: {self.business_id} / {self.name} / {self.status}"


class ZatcaIntegrationAccessToken(BaseUUIDModel):
    integration = models.ForeignKey(
        ZatcaExternalIntegration, on_delete=models.CASCADE, related_name="access_tokens"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    credential_generation = models.PositiveIntegerField(default=1)
    expires_at = models.DateTimeField(db_index=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["integration", "expires_at"], name="zatca_exttok_integ_exp_ix")]

    def save(self, *args, **kwargs):
        self.token_hash = _normalize_text(self.token_hash).lower()
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)


class ZatcaIntegrationDelivery(BaseUUIDModel):
    DIRECTION_INBOUND = "inbound"
    DIRECTION_OUTBOUND = "outbound"
    DIRECTION_CHOICES = ((DIRECTION_INBOUND, "Inbound invoice"), (DIRECTION_OUTBOUND, "Outbound webhook"))
    STATUS_ACCEPTED = "accepted"
    STATUS_DELIVERED = "delivered"
    STATUS_RETRYING = "retrying"
    STATUS_FAILED = "failed"
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = (
        (STATUS_ACCEPTED, "Accepted"), (STATUS_DELIVERED, "Delivered"),
        (STATUS_RETRYING, "Retrying"), (STATUS_FAILED, "Failed"), (STATUS_REJECTED, "Rejected"),
    )

    business = models.ForeignKey(
        "documents.BusinessAccount", on_delete=models.PROTECT, related_name="zatca_integration_deliveries"
    )
    integration = models.ForeignKey(
        ZatcaExternalIntegration, on_delete=models.PROTECT, related_name="deliveries"
    )
    document = models.ForeignKey(
        "documents.Document", on_delete=models.PROTECT, related_name="zatca_integration_deliveries",
        null=True, blank=True,
    )
    direction = models.CharField(max_length=16, choices=DIRECTION_CHOICES, db_index=True)
    event_type = models.CharField(max_length=80, blank=True)
    reference = models.CharField(max_length=180, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, db_index=True)
    idempotency_key_hash = models.CharField(max_length=64)
    payload_sha256 = models.CharField(max_length=64)
    request_payload = models.JSONField(default=dict, blank=True)
    response_payload = models.JSONField(default=dict, blank=True)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_error = models.TextField(blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["integration", "direction", "idempotency_key_hash"],
                name="zatca_extdelivery_idempotency_uq",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "direction", "status", "created_at"], name="zatca_extdelivery_queue_idx"),
            models.Index(fields=["integration", "created_at"], name="zatca_extdeliv_integ_ix"),
            models.Index(fields=["document", "direction"], name="zatca_extdelivery_document_idx"),
        ]

    def save(self, *args, **kwargs):
        self.idempotency_key_hash = _normalize_text(self.idempotency_key_hash).lower()
        self.payload_sha256 = _normalize_text(self.payload_sha256).lower()
        self.last_error = _normalize_text(self.last_error)
        self.request_payload = _normalize_json(self.request_payload)
        self.response_payload = _normalize_json(self.response_payload)
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)


class ZatcaIntegrationWebhookAttempt(BaseUUIDModel):
    delivery = models.ForeignKey(
        ZatcaIntegrationDelivery, on_delete=models.PROTECT, related_name="webhook_attempts"
    )
    attempt_number = models.PositiveIntegerField()
    payload_sha256 = models.CharField(max_length=64)
    signature_sha256 = models.CharField(max_length=64)
    destination_masked = models.CharField(max_length=300)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    response_sha256 = models.CharField(max_length=64, blank=True)
    error_code = models.CharField(max_length=80, blank=True)
    error_message = models.TextField(blank=True)
    attempted_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-attempted_at"]
        constraints = [
            models.UniqueConstraint(fields=["delivery", "attempt_number"], name="zatca_webhook_attempt_number_uq"),
        ]
        indexes = [models.Index(fields=["delivery", "attempted_at"], name="zatca_wh_deliv_attempt_ix")]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("ZATCA external webhook attempt evidence is immutable.")
        self.payload_sha256 = _normalize_text(self.payload_sha256).lower()
        self.signature_sha256 = _normalize_text(self.signature_sha256).lower()
        self.response_sha256 = _normalize_text(self.response_sha256).lower()
        self.destination_masked = _normalize_text(self.destination_masked)
        self.error_code = _normalize_text(self.error_code)
        self.error_message = _normalize_text(self.error_message)
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)


class ZatcaIntegrationAuditEvent(BaseUUIDModel):
    business = models.ForeignKey(
        "documents.BusinessAccount", on_delete=models.PROTECT, related_name="zatca_integration_audit_events"
    )
    integration = models.ForeignKey(
        ZatcaExternalIntegration, on_delete=models.PROTECT, related_name="configuration_audit_events"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="zatca_integration_audit_events", null=True, blank=True,
    )
    action = models.CharField(max_length=80)
    detail = models.TextField(blank=True)
    request_id = models.CharField(max_length=160, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["business", "created_at"], name="zatca_extaud_biz_created_ix"),
            models.Index(fields=["integration", "created_at"], name="zatca_extaud_int_created_ix"),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("ZATCA external integration audit evidence is immutable.")
        self.action = _normalize_text(self.action)
        self.detail = _normalize_text(self.detail)
        self.request_id = _normalize_text(self.request_id)
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)


class ZatcaCredentialLifecycleEvent(BaseUUIDModel):
    business = models.ForeignKey('documents.BusinessAccount', on_delete=models.PROTECT, related_name='zatca_credential_events')
    profile = models.ForeignKey(ZatcaIntegrationProfile, on_delete=models.PROTECT, related_name='credential_events')
    action = models.CharField(max_length=24, choices=ZatcaCredentialLifecycleAction.choices)
    generation = models.PositiveIntegerField()
    status = models.CharField(max_length=24, choices=ZatcaCredentialStatus.choices)
    device_id_snapshot = models.CharField(max_length=255, blank=True)
    credential_fingerprint = models.CharField(max_length=64, blank=True)
    previous_credential_fingerprint = models.CharField(max_length=64, blank=True)
    certificate_serial_number = models.CharField(max_length=255, blank=True)
    certificate_issued_at = models.DateTimeField(null=True, blank=True)
    certificate_expires_at = models.DateTimeField(null=True, blank=True)
    request_reference = models.CharField(max_length=255, blank=True)
    reason = models.TextField(blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='zatca_credential_lifecycle_events', null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['business', 'created_at'], name='zatca_cred_bus_created_idx'),
            models.Index(fields=['profile', 'generation'], name='zatca_cred_prof_gen_idx'),
            models.Index(fields=['profile', 'action'], name='zatca_cred_prof_action_idx'),
            models.Index(fields=['status'], name='zatca_cred_status_idx'),
        ]
        constraints = [
            models.UniqueConstraint(fields=['profile', 'generation', 'action'], name='unique_zatca_credential_generation_action'),
        ]

    def clean(self):
        super().clean()
        if self.profile_id and self.business_id and self.profile.business_id != self.business_id:
            raise ValidationError({'profile': 'Credential lifecycle evidence must stay inside the same business.'})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError('ZATCA credential lifecycle evidence is immutable.')
        self.device_id_snapshot = _normalize_text(self.device_id_snapshot)
        self.credential_fingerprint = _normalize_text(self.credential_fingerprint).lower()
        self.previous_credential_fingerprint = _normalize_text(self.previous_credential_fingerprint).lower()
        self.certificate_serial_number = _normalize_text(self.certificate_serial_number)
        self.request_reference = _normalize_text(self.request_reference)
        self.reason = _normalize_text(self.reason)
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)



class ZatcaPhase2RuntimeControl(BaseUUIDModel):
    name = models.CharField(max_length=120, default='Default Phase 2 runtime')
    phase2_enabled = models.BooleanField(default=False)
    runtime_mode = models.CharField(
        max_length=16,
        choices=ZatcaPhase2RuntimeMode.choices,
        default=ZatcaPhase2RuntimeMode.DEVELOPMENT,
    )
    allow_live_transport = models.BooleanField(default=False)
    require_sdk_validation = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    active_slot = models.PositiveSmallIntegerField(default=1, editable=False)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-is_active', '-updated_at', '-created_at']
        verbose_name = 'ZATCA Phase 2 runtime control'
        verbose_name_plural = 'ZATCA Phase 2 runtime controls'
        indexes = [
            models.Index(fields=['runtime_mode']),
            models.Index(fields=['phase2_enabled']),
            models.Index(fields=['is_active']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['active_slot'],
                condition=Q(is_active=True),
                name='unique_active_zatca_phase2_runtime_control',
            )
        ]

    def clean(self):
        errors = {}
        if self.allow_live_transport and not self.phase2_enabled:
            errors['allow_live_transport'] = 'Enable Phase 2 before allowing live transport.'
        if self.allow_live_transport and self.runtime_mode != ZatcaPhase2RuntimeMode.PRODUCTION:
            errors['allow_live_transport'] = 'Live transport can only be allowed in production runtime mode.'
        if self.phase2_enabled and self.runtime_mode == ZatcaPhase2RuntimeMode.PRODUCTION and not self.require_sdk_validation:
            errors['require_sdk_validation'] = 'SDK validation is required in production runtime mode.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.name = _normalize_text(self.name) or 'Default Phase 2 runtime'
        self.notes = _normalize_text(self.notes)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        status = 'enabled' if self.phase2_enabled else 'disabled'
        return f'{self.name}: {self.runtime_mode} / {status}'


class ZatcaEGSSequence(BaseUUIDModel):
    business = models.ForeignKey(
        'documents.BusinessAccount',
        on_delete=models.CASCADE,
        related_name='zatca_egs_sequences',
    )
    profile = models.OneToOneField(
        ZatcaIntegrationProfile,
        on_delete=models.PROTECT,
        related_name='egs_sequence',
    )
    latest_invoice_counter_value = models.PositiveIntegerField(default=0)
    latest_invoice_hash = models.CharField(max_length=128, blank=True)
    latest_record = models.ForeignKey(
        ZatcaDocumentRecord,
        on_delete=models.SET_NULL,
        related_name='latest_for_egs_sequences',
        null=True,
        blank=True,
    )
    latest_generated_at = models.DateTimeField(null=True, blank=True)

    # Explicit, database-backed reservation state.  These fields intentionally
    # duplicate the legacy metadata keys for one migration window so existing
    # deployments can roll forward without losing an in-flight reservation.
    # Rust/SQLx will later use these columns as the authoritative EGS lease
    # contract instead of parsing JSON metadata.
    reservation_id = models.UUIDField(null=True, blank=True, db_index=True)
    reservation_record = models.ForeignKey(
        ZatcaDocumentRecord,
        on_delete=models.SET_NULL,
        related_name='egs_sequence_reservations',
        null=True,
        blank=True,
    )
    reservation_invoice_counter_value = models.PositiveIntegerField(null=True, blank=True)
    reservation_previous_invoice_hash = models.CharField(max_length=128, blank=True)
    reservation_previous_counter_value = models.PositiveIntegerField(null=True, blank=True)
    reservation_previous_record = models.ForeignKey(
        ZatcaDocumentRecord,
        on_delete=models.SET_NULL,
        related_name='egs_sequence_previous_reservations',
        null=True,
        blank=True,
    )
    reservation_started_at = models.DateTimeField(null=True, blank=True)
    reservation_expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    reservation_heartbeat_at = models.DateTimeField(null=True, blank=True)
    reservation_owner = models.CharField(max_length=160, blank=True)

    is_active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['business_id', 'profile_id']
        verbose_name = 'ZATCA EGS sequence'
        verbose_name_plural = 'ZATCA EGS sequences'
        indexes = [
            models.Index(fields=['business', 'profile']),
            models.Index(fields=['business', 'is_active']),
            models.Index(fields=['latest_invoice_counter_value']),
        ]

    def save(self, *args, **kwargs):
        self.latest_invoice_hash = _normalize_text(self.latest_invoice_hash)
        self.reservation_previous_invoice_hash = _normalize_text(self.reservation_previous_invoice_hash)
        self.reservation_owner = _normalize_text(self.reservation_owner)
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA EGS Sequence: {self.business_id} / {self.profile_id} / {self.latest_invoice_counter_value}'


class ZatcaReportingJob(BaseUUIDModel):
    business = models.ForeignKey(
        'documents.BusinessAccount',
        on_delete=models.CASCADE,
        related_name='zatca_reporting_jobs',
    )
    record = models.OneToOneField(
        ZatcaDocumentRecord,
        on_delete=models.PROTECT,
        related_name='reporting_job',
    )
    status = models.CharField(
        max_length=16,
        choices=ZatcaSubmissionStatus.choices,
        default=ZatcaSubmissionStatus.PENDING,
        db_index=True,
    )
    first_due_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    last_attempt = models.ForeignKey(
        'zatca.ZatcaSubmissionAttempt',
        on_delete=models.SET_NULL,
        related_name='reporting_jobs',
        null=True,
        blank=True,
    )
    attempt_count = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['first_due_at', '-created_at']
        indexes = [
            models.Index(fields=['business', 'status']),
            models.Index(fields=['first_due_at']),
            models.Index(fields=['next_attempt_at']),
        ]

    @property
    def is_overdue(self) -> bool:
        return bool(self.first_due_at and self.status not in {ZatcaSubmissionStatus.SUCCEEDED, ZatcaSubmissionStatus.SKIPPED} and self.first_due_at <= timezone.now())

    def save(self, *args, **kwargs):
        self.last_error = _normalize_text(self.last_error)
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Reporting Job: {self.record_id} / {self.status}'


class ZatcaProductionCutoverApproval(BaseUUIDModel):
    STATUS_APPROVED = 'approved'
    STATUS_REVOKED = 'revoked'

    business = models.ForeignKey(
        'documents.BusinessAccount',
        on_delete=models.PROTECT,
        related_name='zatca_production_cutover_approvals',
    )
    profile = models.ForeignKey(
        ZatcaIntegrationProfile,
        on_delete=models.PROTECT,
        related_name='production_cutover_approvals',
    )
    status = models.CharField(max_length=16, default=STATUS_APPROVED, db_index=True)
    readiness_snapshot = models.JSONField(default=dict, blank=True)
    approval_code = models.CharField(max_length=120, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='zatca_production_cutover_approvals',
        null=True,
        blank=True,
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='zatca_production_cutover_revocations',
        null=True,
        blank=True,
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revocation_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    active_slot = models.PositiveSmallIntegerField(default=1, editable=False)

    class Meta:
        ordering = ['-approved_at', '-created_at']
        verbose_name = 'ZATCA production cutover approval'
        verbose_name_plural = 'ZATCA production cutover approvals'
        indexes = [
            models.Index(fields=['business', 'status']),
            models.Index(fields=['profile', 'status']),
            models.Index(fields=['approved_at']),
            models.Index(fields=['revoked_at']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['profile', 'active_slot'],
                condition=Q(status='approved', revoked_at__isnull=True),
                name='unique_active_zatca_prod_cutover_approval',
            )
        ]

    @property
    def is_active(self) -> bool:
        return self.status == self.STATUS_APPROVED and self.revoked_at is None

    def save(self, *args, **kwargs):
        self.status = _normalize_text(self.status) or self.STATUS_APPROVED
        self.approval_code = _normalize_text(self.approval_code)
        self.revocation_reason = _normalize_text(self.revocation_reason)
        self.notes = _normalize_text(self.notes)
        self.readiness_snapshot = _normalize_json(self.readiness_snapshot)
        if self.status == self.STATUS_APPROVED and self.approved_at is None:
            self.approved_at = timezone.now()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Production Cutover: {self.business_id} / {self.profile_id} / {self.status}'


class ZatcaSubmissionAttempt(BaseUUIDModel):
    business = models.ForeignKey(
        'documents.BusinessAccount',
        on_delete=models.PROTECT,
        related_name='zatca_submission_attempts',
    )
    record = models.ForeignKey(ZatcaDocumentRecord, on_delete=models.CASCADE, related_name='submission_attempts', null=True, blank=True)
    action = models.CharField(max_length=16, choices=ZatcaSubmissionAction.choices)
    status = models.CharField(max_length=16, choices=ZatcaSubmissionStatus.choices, default=ZatcaSubmissionStatus.PENDING, db_index=True)
    queue_name = models.CharField(
        max_length=16,
        choices=ZatcaSubmissionQueue.choices,
        default=ZatcaSubmissionQueue.SANDBOX,
        db_index=True,
    )

    request_payload = models.JSONField(default=dict, blank=True)
    response_payload = models.JSONField(default=dict, blank=True)
    request_hash = models.CharField(max_length=128, blank=True)
    response_hash = models.CharField(max_length=128, blank=True)
    external_reference = models.CharField(max_length=255, blank=True)
    error_message = models.TextField(blank=True)

    remote_status = models.CharField(max_length=64, blank=True, db_index=True)
    remote_message = models.TextField(blank=True)
    remote_error_code = models.CharField(max_length=120, blank=True, db_index=True)
    remote_severity = models.CharField(max_length=16, blank=True)
    is_retryable = models.BooleanField(default=False, db_index=True)
    next_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)

    http_status_code = models.PositiveIntegerField(null=True, blank=True)
    retry_count = models.PositiveIntegerField(default=0)

    pre_submit_review = models.JSONField(default=dict, blank=True)
    pre_submit_review_hash = models.CharField(max_length=128, blank=True)
    pre_submit_confirmed_at = models.DateTimeField(null=True, blank=True)
    pre_submit_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='zatca_pre_submit_confirmations',
        null=True,
        blank=True,
    )
    production_confirmation_text = models.CharField(max_length=120, blank=True)

    submitted_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='zatca_submission_attempts',
        null=True,
        blank=True,
    )

    metadata = models.JSONField(default=dict, blank=True)
    transport_executor = models.CharField(max_length=16, default='rust', db_index=True)
    transport_contract_version = models.PositiveSmallIntegerField(default=1)
    engine_job = models.OneToOneField(
        'engine.EngineJob',
        on_delete=models.PROTECT,
        related_name='zatca_submission_attempt',
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['business', 'action']),
            models.Index(fields=['record', 'action']),
            models.Index(fields=['status']),
            models.Index(fields=['queue_name', 'status']),
            models.Index(fields=['queue_name', 'next_retry_at']),
            models.Index(fields=['remote_status']),
            models.Index(fields=['remote_error_code']),
            models.Index(fields=['is_retryable', 'next_retry_at']),
            models.Index(fields=['submitted_at']),
            models.Index(fields=['completed_at']),
            models.Index(
                fields=['transport_executor', 'status'],
                name='zatca_zatca_transp_8249ff_idx',
            ),
        ]
        permissions = [
            ('manage_zatca_setup', 'Can manage ZATCA setup'),
            ('run_zatca_sandbox_tests', 'Can run ZATCA sandbox/simulation tests'),
            ('create_zatca_production_copy', 'Can create ZATCA production copies'),
            ('submit_zatca_production_document', 'Can submit ZATCA production documents'),
            ('approve_zatca_production_cutover', 'Can approve ZATCA production cutover'),
            ('download_zatca_evidence_pack', 'Can download ZATCA evidence packs'),
        ]

    def clean(self):
        errors = {}
        if self.record_id and self.business_id:
            if getattr(self.record, 'business_id', None) != self.business_id:
                errors['business'] = 'Business must match the linked ZATCA record business.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.request_payload = _normalize_json(self.request_payload)
        self.response_payload = _normalize_json(self.response_payload)
        self.request_hash = _normalize_text(self.request_hash)
        self.response_hash = _normalize_text(self.response_hash)
        self.external_reference = _normalize_text(self.external_reference)
        self.error_message = _normalize_text(self.error_message)
        self.remote_status = _normalize_text(self.remote_status)
        self.remote_message = _normalize_text(self.remote_message)
        self.remote_error_code = _normalize_text(self.remote_error_code)
        self.remote_severity = _normalize_text(self.remote_severity)
        self.queue_name = _normalize_text(self.queue_name) or ZatcaSubmissionQueue.SANDBOX
        self.pre_submit_review = _normalize_json(self.pre_submit_review)
        self.pre_submit_review_hash = _normalize_text(self.pre_submit_review_hash)
        self.production_confirmation_text = _normalize_text(self.production_confirmation_text)
        self.transport_executor = _normalize_text(self.transport_executor) or 'rust'
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Attempt: {self.action} / {self.status} / {self.record_id}'

class ZatcaOrchestrationRun(BaseUUIDModel):
    """Durable Phase 2 orchestration state owned by the Rust runtime.

    Django is the administrative/control plane only. UBL construction, official
    SDK signing/QR/validation, EGS state, transport and recovery are executed by
    the authoritative Rust runtime.
    """

    business = models.ForeignKey(
        'documents.BusinessAccount',
        on_delete=models.PROTECT,
        related_name='zatca_orchestration_runs',
    )
    record = models.ForeignKey(
        ZatcaDocumentRecord,
        on_delete=models.PROTECT,
        related_name='orchestration_runs',
    )
    profile = models.ForeignKey(
        ZatcaIntegrationProfile,
        on_delete=models.PROTECT,
        related_name='orchestration_runs',
    )
    snapshot = models.ForeignKey(
        ZatcaDocumentSnapshot,
        on_delete=models.PROTECT,
        related_name='orchestration_runs',
    )
    engine_job = models.OneToOneField(
        'engine.EngineJob',
        on_delete=models.PROTECT,
        related_name='zatca_orchestration_run',
    )
    transport_attempt = models.ForeignKey(
        ZatcaSubmissionAttempt,
        on_delete=models.PROTECT,
        related_name='orchestration_runs',
        null=True,
        blank=True,
    )

    state = models.CharField(max_length=32, default='queued', db_index=True)
    contract_version = models.PositiveSmallIntegerField(default=1)
    expected_snapshot_hash = models.CharField(max_length=128)
    expected_record_updated_at = models.DateTimeField()
    reservation_id = models.UUIDField(null=True, blank=True, db_index=True)
    reserved_invoice_counter_value = models.PositiveIntegerField(null=True, blank=True)
    reserved_previous_invoice_hash = models.CharField(max_length=128, blank=True)
    compliance_artifact_path = models.CharField(max_length=500, blank=True)
    compliance_artifact_hash = models.CharField(max_length=128, blank=True)
    compliance_result = models.JSONField(default=dict, blank=True)
    last_error_code = models.CharField(max_length=128, blank=True)
    last_error_message = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['record'],
                condition=Q(state__in=['queued', 'reserving', 'processing', 'payload_ready', 'finalizing', 'transport_queued']),
                name='unique_active_zatca_orchestration_per_record',
            ),
        ]
        indexes = [
            models.Index(fields=['business', 'state', 'created_at'], name='zatca_orch_business_idx'),
            models.Index(fields=['profile', 'state', 'created_at'], name='zatca_orch_profile_idx'),
            models.Index(fields=['state', 'updated_at'], name='zatca_orch_state_idx'),
        ]

    def save(self, *args, **kwargs):
        self.state = _normalize_text(self.state) or 'queued'
        self.expected_snapshot_hash = _normalize_text(self.expected_snapshot_hash)
        self.reserved_previous_invoice_hash = _normalize_text(self.reserved_previous_invoice_hash)
        self.compliance_artifact_path = _normalize_text(self.compliance_artifact_path)
        self.compliance_artifact_hash = _normalize_text(self.compliance_artifact_hash)
        self.last_error_code = _normalize_text(self.last_error_code)
        self.last_error_message = _normalize_text(self.last_error_message)
        self.compliance_result = _normalize_json(self.compliance_result)
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Orchestration: {self.record_id} / {self.state}'


class ZatcaTransportExchange(BaseUUIDModel):
    """One immutable-ish network exchange executed by the Rust transport worker.

    A single ZatcaSubmissionAttempt may have multiple exchanges when an explicit
    retry is safe. Keeping exchanges separate preserves the real HTTP audit trail
    instead of overwriting prior remote responses.
    """

    submission_attempt = models.ForeignKey(
        ZatcaSubmissionAttempt,
        on_delete=models.PROTECT,
        related_name='transport_exchanges',
    )
    engine_job = models.ForeignKey(
        'engine.EngineJob',
        on_delete=models.PROTECT,
        related_name='zatca_transport_exchanges',
    )
    engine_attempt_number = models.PositiveIntegerField()
    state = models.CharField(max_length=20, default='sending', db_index=True)
    action = models.CharField(max_length=16, choices=ZatcaSubmissionAction.choices)
    environment = models.CharField(max_length=16, choices=ZatcaEnvironment.choices)
    request_hash = models.CharField(max_length=128, blank=True)
    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    http_status_code = models.PositiveIntegerField(null=True, blank=True)
    response_payload = models.JSONField(default=dict, blank=True)
    response_hash = models.CharField(max_length=128, blank=True)
    external_reference = models.CharField(max_length=255, blank=True)
    remote_status = models.CharField(max_length=64, blank=True, db_index=True)
    remote_message = models.TextField(blank=True)
    remote_error_code = models.CharField(max_length=120, blank=True, db_index=True)
    remote_severity = models.CharField(max_length=16, blank=True)
    retryable = models.BooleanField(default=False, db_index=True)
    retry_after_seconds = models.PositiveIntegerField(null=True, blank=True)
    error_kind = models.CharField(max_length=64, blank=True, db_index=True)
    error_message = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-started_at', '-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['engine_job', 'engine_attempt_number'],
                name='unique_zatca_transport_engine_attempt',
            ),
        ]
        indexes = [
            models.Index(fields=['submission_attempt', 'started_at'], name='zatca_xchg_attempt_idx'),
            models.Index(fields=['state', 'started_at'], name='zatca_xchg_state_idx'),
            models.Index(fields=['environment', 'action', 'started_at'], name='zatca_xchg_lane_idx'),
        ]

    def save(self, *args, **kwargs):
        for field in (
            'state', 'request_hash', 'response_hash', 'external_reference', 'remote_status',
            'remote_message', 'remote_error_code', 'remote_severity', 'error_kind', 'error_message',
        ):
            setattr(self, field, _normalize_text(getattr(self, field, '')))
        self.response_payload = _normalize_json(self.response_payload)
        self.metadata = _normalize_json(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'ZATCA Transport Exchange: {self.submission_attempt_id} / {self.engine_attempt_number} / {self.state}'
