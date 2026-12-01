import re
from types import SimpleNamespace
from typing import Any

from django.db import transaction
from rest_framework import serializers

from apps.zatca.models import (
    ZatcaDocumentRecord,
    ZatcaCredentialLifecycleEvent,
    ZatcaEGSSequence,
    ZatcaIntegrationProfile,
    ZatcaIssuingBranch,
    ZatcaProductionCutoverApproval,
    ZatcaReportingJob,
    ZatcaSubmissionAttempt,
)
from apps.zatca.services.phase2.config import is_phase2_production_runtime
from apps.zatca.services.phase2.credentials import build_profile_credential_isolation_issues
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle_dict
from apps.zatca.services.phase2.reporting_queue import build_reporting_queue_state_dict
from apps.zatca.services.phase2.evidence_policy import build_evidence_security_summary


SAUDI_VAT_RE = re.compile(r'^3[0-9]{13}3$')


def normalize_saudi_vat_number(value) -> str:
    return re.sub(r'\D+', '', str(value or ''))


class ZatcaDocumentRecordSerializer(serializers.ModelSerializer):
    readiness_summary = serializers.SerializerMethodField(read_only=True)
    document_mode = serializers.SerializerMethodField(read_only=True)
    document_mode_display = serializers.SerializerMethodField(read_only=True)
    profile_environment = serializers.SerializerMethodField(read_only=True)
    business_lifecycle = serializers.SerializerMethodField(read_only=True)
    evidence_security = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ZatcaDocumentRecord
        fields = '__all__'
        read_only_fields = [
            'id', 'business', 'document', 'invoice_kind', 'invoice_profile', 'phase_level',
            'compliance_status', 'canonical_payload', 'validation_errors', 'qr_code_base64',
            'payload_hash', 'xml_hash', 'xml_content', 'xml_artifact_path',
            'signed_xml_artifact_path', 'submitted_xml_artifact_path', 'cleared_xml_content',
            'cleared_xml_artifact_path', 'official_xml_hash', 'integration_profile',
            'previous_invoice_hash', 'invoice_counter_value', 'sdk_validation_status',
            'sdk_validation_message', 'sdk_validated_at', 'last_compliance_message',
            'validated_at', 'phase1_synced_at', 'phase2_synced_at',
            'last_submission_reference', 'is_immutable', 'locked_at', 'created_at', 'updated_at',
        ]

    def get_document_mode(self, instance) -> str:
        return str(getattr(getattr(instance, 'document', None), 'document_mode', '') or '')

    def get_document_mode_display(self, instance) -> str:
        document = getattr(instance, 'document', None)
        return document.get_document_mode_display() if document is not None and hasattr(document, 'get_document_mode_display') else ''

    def get_profile_environment(self, instance) -> str:
        return str(getattr(getattr(instance, 'integration_profile', None), 'environment', '') or '')

    def get_business_lifecycle(self, instance) -> dict[str, Any]:
        return build_phase2_business_lifecycle_dict(getattr(instance, 'document', None), record=instance)

    def get_evidence_security(self, instance) -> dict[str, Any]:
        return build_evidence_security_summary(instance)

    def get_readiness_summary(self, instance) -> dict[str, Any] | None:
        if str(getattr(instance, 'phase_level', '') or '') != 'phase2':
            return None
        if instance.business_id is None:
            return evaluate_phase2_readiness(profile=None, document=instance.document).as_dict()
        profile = getattr(instance.business, 'zatca_integration_profiles', None)
        active_profile = None
        if profile is not None:
            active_profile = instance.business.zatca_integration_profiles.filter(is_active=True).order_by('-updated_at', '-created_at').first()
        return evaluate_phase2_readiness(profile=active_profile, document=instance.document).as_dict()


class ZatcaIntegrationProfileSerializer(serializers.ModelSerializer):
    name = serializers.CharField(required=False, allow_blank=True, write_only=True)
    branch_name = serializers.CharField(required=False, allow_blank=True)
    vat_number = serializers.CharField(required=False, allow_blank=True, write_only=True)
    commercial_registration_number = serializers.CharField(required=False, allow_blank=True, write_only=True)
    legal_name = serializers.CharField(required=False, allow_blank=True, write_only=True)

    display_name = serializers.SerializerMethodField(read_only=True)
    business_vat_number = serializers.SerializerMethodField(read_only=True)
    business_commercial_registration_number = serializers.SerializerMethodField(read_only=True)
    business_legal_name = serializers.SerializerMethodField(read_only=True)


    csid_reference_masked = serializers.SerializerMethodField(read_only=True)
    secret_reference_masked = serializers.SerializerMethodField(read_only=True)
    production_csid_reference_masked = serializers.SerializerMethodField(read_only=True)
    production_secret_reference_masked = serializers.SerializerMethodField(read_only=True)
    production_certificate_reference_masked = serializers.SerializerMethodField(read_only=True)
    certificate_reference_masked = serializers.SerializerMethodField(read_only=True)
    private_key_reference_masked = serializers.SerializerMethodField(read_only=True)
    private_key_password_reference_masked = serializers.SerializerMethodField(read_only=True)
    csr_reference_masked = serializers.SerializerMethodField(read_only=True)
    readiness_summary = serializers.SerializerMethodField(read_only=True)

    RUST_MANAGED_FIELDS = frozenset({
        'onboarding_status',
        'csid_reference', 'secret_reference',
        'production_csid_reference', 'production_secret_reference',
        'production_certificate_reference', 'certificate_reference',
        'private_key_reference', 'private_key_password_reference', 'csr_reference',
    })

    def to_internal_value(self, data):
        attempted = sorted(field for field in self.RUST_MANAGED_FIELDS if field in data)
        if attempted:
            raise serializers.ValidationError({
                field: 'This field is managed exclusively by the Rust ZATCA runtime.'
                for field in attempted
            })
        if 'metadata' in data:
            raise serializers.ValidationError({
                'metadata': 'Raw ZATCA profile metadata is server-managed. Use the dedicated branch/onboarding fields instead.'
            })
        return super().to_internal_value(data)

    class Meta:
        model = ZatcaIntegrationProfile
        fields = [
            'id', 'business', 'name', 'display_name', 'environment', 'transport_mode', 'onboarding_status',
            'solution_name', 'device_id', 'issuing_branch', 'branch_name', 'vat_number', 'commercial_registration_number', 'legal_name',
            'business_vat_number', 'business_commercial_registration_number', 'business_legal_name',
            'csid_reference_masked', 'secret_reference_masked',
            'production_csid_reference_masked', 'production_secret_reference_masked',
            'production_certificate_reference_masked', 'certificate_reference_masked',
            'private_key_reference_masked', 'private_key_password_reference_masked', 'csr_reference_masked',
            'certificate_serial_number', 'certificate_issued_at', 'certificate_expires_at',
            'production_credential_status', 'credential_generation', 'credential_rotated_at', 'credential_revoked_at', 'replaces_profile',
            'phase2_enabled', 'is_active', 'metadata', 'last_error', 'onboarded_at', 'created_at', 'updated_at',
            'readiness_summary',
        ]
        read_only_fields = [
            'id', 'business', 'onboarding_status',
            'last_error', 'onboarded_at', 'certificate_serial_number', 'certificate_issued_at',
            'certificate_expires_at', 'production_credential_status', 'credential_generation', 'credential_rotated_at', 'credential_revoked_at',
            'created_at', 'updated_at', 'readiness_summary', 'display_name',
            'business_vat_number', 'business_commercial_registration_number', 'business_legal_name',
            'csid_reference_masked', 'secret_reference_masked',
            'production_csid_reference_masked', 'production_secret_reference_masked',
            'production_certificate_reference_masked', 'certificate_reference_masked',
            'private_key_reference_masked', 'private_key_password_reference_masked', 'csr_reference_masked',
        ]

    def create(self, validated_data):
        replacement = validated_data.get('replaces_profile')
        request = self.context.get('request')
        with transaction.atomic():
            profile = super().create(validated_data)
            if replacement is not None:
                ZatcaCredentialLifecycleEvent.objects.create(
                    business=profile.business,
                    profile=profile,
                    action='replacement',
                    generation=0,
                    status='not_issued',
                    device_id_snapshot=profile.device_id,
                    request_reference=f'replaces:{replacement.pk}',
                    reason='Replacement EGS profile created for retained credential/device history.',
                    actor=getattr(request, 'user', None) if getattr(getattr(request, 'user', None), 'is_authenticated', False) else None,
                    metadata={'replaces_profile_id': str(replacement.pk), 'secret_material_retained_outside_event': True},
                )
        return profile

    def get_readiness_summary(self, instance) -> dict[str, Any]:
        return evaluate_phase2_readiness(profile=instance).as_dict()

    def get_display_name(self, instance) -> str:
        business = getattr(instance, 'business', None)
        return getattr(business, 'name', '') or f'ZATCA {instance.environment.title()} Profile'

    def get_business_vat_number(self, instance) -> str:
        return getattr(getattr(instance, 'business', None), 'vat_number', '') or ''

    def get_business_commercial_registration_number(self, instance) -> str:
        return getattr(getattr(instance, 'business', None), 'commercial_registration_number', '') or ''

    def get_business_legal_name(self, instance) -> str:
        business = getattr(instance, 'business', None)
        return getattr(business, 'legal_name', '') or getattr(business, 'name', '') or ''

    def _mask_reference(self, instance, field_name) -> str:
        value = str(getattr(instance, field_name, '') or '').strip()
        if not value:
            return ''
        if len(value) <= 6:
            return '***'
        return f"{value[:3]}***{value[-3:]}"

    def get_csid_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'csid_reference')

    def get_secret_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'secret_reference')

    def get_production_csid_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'production_csid_reference')

    def get_production_secret_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'production_secret_reference')

    def get_production_certificate_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'production_certificate_reference')

    def get_certificate_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'certificate_reference')

    def get_private_key_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'private_key_reference')

    def get_private_key_password_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'private_key_password_reference')

    def get_csr_reference_masked(self, instance) -> str:
        return self._mask_reference(instance, 'csr_reference')

    def validate(self, attrs):
        business = self.context.get('business') or getattr(self.instance, 'business', None)
        errors = {}
        device_id = str(attrs.get('device_id') or getattr(self.instance, 'device_id', '') or '').strip()
        solution_name = str(attrs.get('solution_name') or getattr(self.instance, 'solution_name', '') or '').strip()
        environment = str(attrs.get('environment') or getattr(self.instance, 'environment', '') or '').strip()
        transport_mode = str(attrs.get('transport_mode') or getattr(self.instance, 'transport_mode', '') or '').strip()
        phase2_enabled = attrs.get('phase2_enabled', getattr(self.instance, 'phase2_enabled', False))
        replacement = attrs.get('replaces_profile', getattr(self.instance, 'replaces_profile', None))
        if replacement is not None:
            if self.instance is not None and replacement.pk == self.instance.pk:
                errors['replaces_profile'] = 'A replacement EGS cannot reference itself.'
            if business is not None and replacement.business_id != business.id:
                errors['replaces_profile'] = 'Replacement EGS profiles must belong to the current business.'
            if str(replacement.environment or '') != environment:
                errors['replaces_profile'] = 'Replacement EGS profiles must remain in the same ZATCA environment.'

        if self.instance is not None:
            current_environment = str(getattr(self.instance, 'environment', '') or '').strip()
            if 'environment' in attrs and environment != current_environment:
                errors['environment'] = 'A ZATCA profile environment is immutable. Create a separate profile for another environment.'

            credential_fields = (
                'csid_reference', 'secret_reference', 'certificate_reference', 'private_key_reference',
                'production_csid_reference', 'production_secret_reference', 'production_certificate_reference',
            )
            identity_locked = (
                str(getattr(self.instance, 'onboarding_status', '') or '').strip().lower() not in {'', 'not_started'}
                or any(bool(str(getattr(self.instance, field, '') or '').strip()) for field in credential_fields)
                or ZatcaEGSSequence.objects.filter(profile=self.instance).exists()
                or self.instance.document_records.exists()
                or self.instance.document_snapshots.exists()
            )
            branch_input = attrs.get('issuing_branch', serializers.empty)
            identity_changes = {
                'solution_name': ('solution_name' in attrs and solution_name != str(getattr(self.instance, 'solution_name', '') or '').strip()),
                'device_id': ('device_id' in attrs and device_id != str(getattr(self.instance, 'device_id', '') or '').strip()),
                'issuing_branch': (branch_input is not serializers.empty and getattr(branch_input, 'pk', branch_input) != getattr(self.instance, 'issuing_branch_id', None)),
                'branch_name': ('branch_name' in attrs and str(attrs['branch_name'] or '').strip() != str((getattr(self.instance, 'metadata', None) or {}).get('branch_name') or '').strip()),
            }
            if identity_locked:
                for field, changed in identity_changes.items():
                    if changed:
                        errors[field] = 'This EGS identity is locked after onboarding or Phase 2 history begins. Create a replacement profile instead.'

            active_approval = self.instance.production_cutover_approvals.filter(status='approved', revoked_at__isnull=True).exists()
            if active_approval:
                if 'transport_mode' in attrs and transport_mode != str(getattr(self.instance, 'transport_mode', '') or '').strip():
                    errors['transport_mode'] = 'Revoke the active production cutover approval before changing transport mode.'
                if 'is_active' in attrs and attrs.get('is_active') is False:
                    errors['is_active'] = 'Revoke the active production cutover approval before deactivating this profile.'
                if 'phase2_enabled' in attrs and attrs.get('phase2_enabled') is False:
                    errors['phase2_enabled'] = 'Revoke the active production cutover approval before disabling Phase 2 on this profile.'

            sequence = ZatcaEGSSequence.objects.filter(profile=self.instance).first()
            in_flight_reporting = ZatcaReportingJob.objects.filter(
                record__integration_profile=self.instance,
            ).exclude(status__in=['succeeded', 'skipped']).exists()
            has_reservation = bool(sequence and getattr(sequence, 'reservation_id', None))
            retiring = (
                ('is_active' in attrs and attrs.get('is_active') is False and bool(getattr(self.instance, 'is_active', False)))
                or ('phase2_enabled' in attrs and attrs.get('phase2_enabled') is False and bool(getattr(self.instance, 'phase2_enabled', False)))
            )
            if retiring and (in_flight_reporting or has_reservation):
                errors['is_active'] = 'This EGS has an in-flight reporting job or legal sequence reservation. Complete recovery/reconciliation before retirement.'

        branch = attrs.get('issuing_branch', getattr(self.instance, 'issuing_branch', None))
        if phase2_enabled and environment == 'production' and branch is None:
            errors['issuing_branch'] = 'A production Phase 2 EGS must be bound to an authoritative issuing branch.'
        if branch is not None:
            if business is not None and branch.business_id != business.id:
                errors['issuing_branch'] = 'The issuing branch must belong to the current business.'
            if branch.status != ZatcaIssuingBranch.STATUS_ACTIVE:
                errors['issuing_branch'] = 'Only an active issuing branch can receive a new EGS binding.'

        if phase2_enabled and not solution_name:
            errors['solution_name'] = 'Solution name is required for a Phase 2 profile.'
        if phase2_enabled and not device_id:
            errors['device_id'] = 'Device ID / EGS unit is required for a Phase 2 profile.'
        if environment == 'production' and transport_mode == 'live' and not is_phase2_production_runtime():
            errors['environment'] = 'Production profiles are blocked while the admin Phase 2 runtime is in development mode.'

        credential_probe = SimpleNamespace(
            environment=environment,
            transport_mode=transport_mode,
            csid_reference=attrs.get('csid_reference', getattr(self.instance, 'csid_reference', '')),
            secret_reference=attrs.get('secret_reference', getattr(self.instance, 'secret_reference', '')),
            production_csid_reference=attrs.get('production_csid_reference', getattr(self.instance, 'production_csid_reference', '')),
            production_secret_reference=attrs.get('production_secret_reference', getattr(self.instance, 'production_secret_reference', '')),
        )
        credential_issues = [
            item for item in build_profile_credential_isolation_issues(credential_probe)
            if item.get('kind') != 'missing_production_credential_reference'
        ]
        if credential_issues:
            errors['credential_isolation'] = [item['message'] for item in credential_issues]

        if business is not None:
            metadata = dict(attrs.get('metadata') or getattr(self.instance, 'metadata', None) or {})
            legacy_branch_name = attrs.pop('branch_name', None)
            branch = attrs.get('issuing_branch', getattr(self.instance, 'issuing_branch', None))
            if branch is not None:
                metadata['branch_id'] = str(branch.pk)
                metadata['issuing_branch_id'] = str(branch.pk)
                metadata['branch_name'] = str(branch.name or '').strip()
            elif legacy_branch_name is not None:
                metadata['branch_name'] = str(legacy_branch_name).strip()
            attrs['metadata'] = metadata

            legal_name = attrs.pop('legal_name', None)
            vat_number = attrs.pop('vat_number', None)
            cr_number = attrs.pop('commercial_registration_number', None)
            business_name = attrs.pop('name', None)

            effective_vat_number = normalize_saudi_vat_number(
                vat_number if vat_number is not None else getattr(business, 'vat_number', '')
            )
            if phase2_enabled and not SAUDI_VAT_RE.fullmatch(effective_vat_number):
                errors['vat_number'] = (
                    'Saudi VAT number must contain 15 digits, start with 3 and end with 3.'
                )

            effective_cr_number = str(cr_number if cr_number is not None else getattr(business, 'commercial_registration_number', '') or '').strip()
            if phase2_enabled and not effective_cr_number:
                errors['commercial_registration_number'] = 'Commercial registration number is required for Phase 2 onboarding.'

            effective_legal_name = str(legal_name if legal_name is not None else getattr(business, 'legal_name', '') or getattr(business, 'name', '') or '').strip()
            if phase2_enabled and not effective_legal_name:
                errors['legal_name'] = 'Legal name is required for Phase 2 onboarding.'

            if errors:
                raise serializers.ValidationError(errors)

            changed = False
            if business_name is not None and hasattr(business, 'name'):
                business.name = str(business_name).strip()
                changed = True
            if legal_name is not None and hasattr(business, 'legal_name'):
                business.legal_name = str(legal_name).strip()
                changed = True
            if vat_number is not None and hasattr(business, 'vat_number'):
                business.vat_number = normalize_saudi_vat_number(vat_number)
                changed = True
            if cr_number is not None and hasattr(business, 'commercial_registration_number'):
                business.commercial_registration_number = str(cr_number).strip()
                changed = True
            if changed:
                business.save()

        elif errors:
            raise serializers.ValidationError(errors)

        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['name'] = data.get('display_name') or data.get('name') or ''
        data['branch_name'] = getattr(getattr(instance, 'issuing_branch', None), 'name', '') or (getattr(instance, 'metadata', None) or {}).get('branch_name', '')
        data['issuing_branch'] = str(instance.issuing_branch_id) if instance.issuing_branch_id else None
        data['vat_number'] = self.get_business_vat_number(instance)
        data['commercial_registration_number'] = self.get_business_commercial_registration_number(instance)
        data['legal_name'] = self.get_business_legal_name(instance)
        return data


class ZatcaEGSSequenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = ZatcaEGSSequence
        fields = '__all__'
        read_only_fields = [
            'id', 'business', 'profile', 'latest_invoice_counter_value',
            'latest_invoice_hash', 'latest_record', 'latest_generated_at',
            'is_active', 'metadata', 'created_at', 'updated_at',
        ]


class ZatcaReportingJobSerializer(serializers.ModelSerializer):
    is_overdue = serializers.BooleanField(read_only=True)
    queue_state = serializers.SerializerMethodField(read_only=True)
    queue_status = serializers.SerializerMethodField(read_only=True)
    queue_status_label = serializers.SerializerMethodField(read_only=True)
    next_action_label = serializers.SerializerMethodField(read_only=True)
    can_retry_now = serializers.SerializerMethodField(read_only=True)
    needs_attention = serializers.SerializerMethodField(read_only=True)
    document_id = serializers.SerializerMethodField(read_only=True)
    document_number = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ZatcaReportingJob
        fields = '__all__'
        read_only_fields = [
            'id', 'business', 'record', 'status', 'first_due_at', 'next_attempt_at',
            'last_attempt', 'attempt_count', 'last_error', 'metadata', 'is_overdue',
            'queue_state', 'queue_status', 'queue_status_label', 'next_action_label',
            'can_retry_now', 'needs_attention', 'document_id', 'document_number',
            'created_at', 'updated_at',
        ]

    def _queue_state(self, instance) -> dict[str, Any]:
        return build_reporting_queue_state_dict(instance)

    def get_queue_state(self, instance) -> dict[str, Any]:
        return self._queue_state(instance)

    def get_queue_status(self, instance) -> str:
        return str(self._queue_state(instance).get('key') or '')

    def get_queue_status_label(self, instance) -> str:
        return str(self._queue_state(instance).get('label') or '')

    def get_next_action_label(self, instance) -> str:
        return str(self._queue_state(instance).get('next_action_label') or '')

    def get_can_retry_now(self, instance) -> bool:
        return bool(self._queue_state(instance).get('can_retry_now'))

    def get_needs_attention(self, instance) -> bool:
        return bool(self._queue_state(instance).get('needs_attention'))

    def get_document_id(self, instance) -> str:
        document = getattr(getattr(instance, 'record', None), 'document', None)
        return str(getattr(document, 'id', '') or '')

    def get_document_number(self, instance) -> str:
        document = getattr(getattr(instance, 'record', None), 'document', None)
        return str(getattr(document, 'document_number', '') or getattr(document, 'title', '') or '')


class ZatcaProductionCutoverApprovalSerializer(serializers.ModelSerializer):
    is_active = serializers.BooleanField(read_only=True)
    profile_environment = serializers.SerializerMethodField(read_only=True)
    profile_transport_mode = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ZatcaProductionCutoverApproval
        fields = [
            'id', 'business', 'profile', 'status', 'readiness_snapshot', 'approval_code',
            'approved_by', 'approved_at', 'revoked_by', 'revoked_at', 'revocation_reason',
            'notes', 'is_active', 'profile_environment', 'profile_transport_mode',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'business', 'profile', 'status', 'readiness_snapshot', 'approval_code',
            'approved_by', 'approved_at', 'revoked_by', 'revoked_at', 'revocation_reason',
            'is_active', 'profile_environment', 'profile_transport_mode', 'created_at', 'updated_at',
        ]

    def get_profile_environment(self, instance) -> str:
        return getattr(getattr(instance, 'profile', None), 'environment', '') or ''

    def get_profile_transport_mode(self, instance) -> str:
        return getattr(getattr(instance, 'profile', None), 'transport_mode', '') or ''


class ZatcaSubmissionAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = ZatcaSubmissionAttempt
        fields = '__all__'
        read_only_fields = [
            'id', 'business', 'record', 'action', 'status', 'request_payload',
            'response_payload', 'request_hash', 'response_hash', 'external_reference',
            'error_message', 'remote_status', 'remote_message', 'remote_error_code',
            'remote_severity', 'is_retryable', 'next_retry_at', 'http_status_code',
            'retry_count', 'queue_name', 'pre_submit_review', 'pre_submit_review_hash',
            'pre_submit_confirmed_at', 'pre_submit_confirmed_by', 'production_confirmation_text',
            'submitted_at', 'completed_at', 'created_by', 'metadata', 'transport_executor',
            'transport_contract_version', 'engine_job',
            'created_at', 'updated_at',
        ]
