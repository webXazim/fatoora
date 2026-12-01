from __future__ import annotations

from django.http import HttpResponse
from django.shortcuts import get_object_or_404

from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.business_access.services import has_platform_tenant_access
from apps.api.v1.common.business import get_current_business
from apps.billing.services import user_has_zatca_compliance_access
from apps.documents.models import Document
from apps.zatca.api.serializers import (
    ZatcaDocumentRecordSerializer,
    ZatcaEGSSequenceSerializer,
    ZatcaIntegrationProfileSerializer,
    ZatcaProductionCutoverApprovalSerializer,
    ZatcaReportingJobSerializer,
    ZatcaSubmissionAttemptSerializer,
)
from apps.zatca.enums import ZatcaEnvironment
from apps.zatca.models import (
    ZatcaDocumentRecord,
    ZatcaEGSSequence,
    ZatcaIntegrationProfile,
    ZatcaProductionCutoverApproval,
    ZatcaReportingJob,
    ZatcaSubmissionAttempt,
)
from apps.zatca.selectors import get_or_none_active_profile, get_record_for_document
from apps.zatca.services.phase2.compliance_matrix import build_phase2_compliance_matrix
from apps.zatca.services.phase2.config import is_phase2_enabled, is_phase2_production_runtime
from apps.zatca.services.phase2.evidence import build_zatca_evidence_manifest, build_zatca_evidence_pack, evidence_pack_filename
from apps.zatca.services.phase2.audit import list_phase2_audit_events, log_phase2_audit_event
from apps.zatca.services.phase2.evidence_policy import assert_phase2_evidence_access, record_phase2_evidence_access
from apps.zatca.services.phase2.final_readiness import build_final_compliance_readiness
from apps.zatca.services.phase2.lane_setup import build_phase2_lane_setup_report
from apps.zatca.services.phase2.official_testing_plan import build_official_testing_plan
from apps.zatca.services.phase2.official_testing_dossier import (
    build_official_testing_dossier,
    build_official_testing_dossier_manifest,
    official_testing_dossier_filename,
)
from apps.zatca.services.phase2.cutover import (
    approve_production_cutover,
    build_production_cutover_readiness,
    revoke_production_cutover,
)
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.production_submit import build_production_pre_submit_review, PRODUCTION_SUBMIT_CONFIRMATION_PHRASE
from apps.zatca.services.phase2.production_safety_qa import build_a2docs_production_safety_qa
from apps.zatca.services.phase2.production_onboarding import build_production_onboarding_readiness
from apps.zatca.services.phase2.operations import build_phase2_operations_center
from apps.zatca.services.phase2.notifications import build_phase2_notification_center
from apps.zatca.services.phase2.ui_access import build_phase2_ui_access_policy
from apps.zatca.services.phase2.requirements import build_phase2_onboarding_requirements
from apps.zatca.services.phase2.transport_hardening import build_transport_health


class ZatcaAccessMixin:
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        from apps.billing.entitlements import retained_product_read_access
        from apps.business_access.services import resolve_access_business
        retained_read = request.method in ("GET", "HEAD", "OPTIONS") and retained_product_read_access(
            user=request.user, business=resolve_access_business(request), product_code="zatca",
        )
        if not user_has_zatca_compliance_access(request.user) and not retained_read:
            raise ValidationError({
                'billing': 'A ZATCA Compliance plan is required for Phase 2 operations.',
                'billing_url': '/billing?required=zatca',
            })
        if not is_phase2_enabled():
            raise ValidationError({'zatca': 'ZATCA Phase 2 is disabled by the active runtime control.'})



def _is_production_profile(profile) -> bool:
    return str(getattr(profile, 'environment', '') or '').strip().lower() == ZatcaEnvironment.PRODUCTION


def _block_production_testing_profile(profile, *, action_label: str) -> None:
    """Keep production profiles out of sandbox/testing-only actions.

    Production onboarding and live submission have their own endpoints/gates. The
    Testing-plan/dossier controls are intentionally reserved for sandbox/simulation
    profiles so a user cannot accidentally mix test evidence with a production
    document through the production lane.
    """
    if profile is not None and _is_production_profile(profile):
        raise ValidationError({
            'zatca': (
                f'{action_label} is not available for production profiles. '
                'Switch to a sandbox/simulation profile for testing, or use the '
                'production onboarding, Production CSID, cutover, and live submission flow.'
            )
        })


def _user_can_manage_zatca_setup(user, *, business) -> bool:
    if not getattr(user, 'is_authenticated', False):
        return False
    if has_platform_tenant_access(user):
        return True
    if getattr(business, 'owner_id', None) == getattr(user, 'pk', None):
        return True
    return bool(user.has_perm('zatca.manage_zatca_setup'))


def _assert_manage_zatca_setup(request, *, business) -> None:
    if not _user_can_manage_zatca_setup(getattr(request, 'user', None), business=business):
        raise PermissionDenied('ZATCA integration-profile administration requires the business owner or zatca.manage_zatca_setup permission.')


def _user_can_manage_zatca_cutover(user, *, business) -> bool:
    if not getattr(user, 'is_authenticated', False):
        return False
    if has_platform_tenant_access(user):
        return True
    if getattr(business, 'owner_id', None) == getattr(user, 'pk', None):
        return True
    return bool(user.has_perm('zatca.approve_zatca_production_cutover'))


def _assert_manage_zatca_cutover(request, *, business) -> None:
    if not _user_can_manage_zatca_cutover(getattr(request, 'user', None), business=business):
        raise PermissionDenied('Production cutover approval requires the business owner or zatca.approve_zatca_production_cutover permission.')


def _get_profile_for_phase2_action(request, *, business, payload=None):
    """Resolve a Phase 2 profile explicitly so sandbox and production never bleed together.

    Preferred inputs:
    - profile_id in POST body for mutating actions
    - profile_id query param for GET readiness checks
    - environment query/body param as a controlled fallback

    If nothing is provided, keep backward compatibility by using the latest active
    profile, but callers should pass profile_id from the UI.
    """
    payload = payload or {}
    profile_id = str((payload.get('profile_id') if hasattr(payload, 'get') else '') or request.query_params.get('profile_id') or '').strip()
    if profile_id:
        return get_object_or_404(ZatcaIntegrationProfile, pk=profile_id, business=business)

    environment = str((payload.get('environment') if hasattr(payload, 'get') else '') or request.query_params.get('environment') or '').strip()
    if environment:
        return get_or_none_active_profile(business=business, environment=environment)

    return get_or_none_active_profile(business=business)


class ZatcaIntegrationProfileViewSet(ZatcaAccessMixin, viewsets.ModelViewSet):
    serializer_class = ZatcaIntegrationProfileSerializer
    permission_classes = [permissions.IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.method not in permissions.SAFE_METHODS:
            _assert_manage_zatca_setup(request, business=get_current_business(request))

    def get_queryset(self):
        business = get_current_business(self.request)
        return ZatcaIntegrationProfile.objects.filter(business=business).order_by('-is_active', '-updated_at', '-created_at')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['request'] = self.request
        context['business'] = get_current_business(self.request)
        return context

    def perform_create(self, serializer):
        serializer.save(business=get_current_business(self.request))

    def perform_destroy(self, instance):
        has_credentials = any(bool(str(getattr(instance, field, '') or '').strip()) for field in (
            'csid_reference', 'secret_reference', 'certificate_reference', 'private_key_reference',
            'production_csid_reference', 'production_secret_reference', 'production_certificate_reference',
        ))
        has_history = (
            has_credentials
            or str(instance.onboarding_status or '').strip().lower() not in {'', 'not_started'}
            or instance.document_records.exists()
            or instance.document_snapshots.exists()
            or ZatcaEGSSequence.objects.filter(profile=instance).exists()
            or instance.production_cutover_approvals.exists()
            or instance.credential_events.exists()
            or instance.replacement_profiles.exists()
            or bool(instance.replaces_profile_id)
        )
        if has_history:
            raise ValidationError({
                'zatca': (
                    'This ZATCA profile already has onboarding, EGS, document, credential, or cutover history and cannot be deleted. '
                    'Deactivate/retire it through the controlled lifecycle instead.'
                )
            })
        instance.delete()

    @action(detail=False, methods=['get'], url_path='active')
    def active(self, request):
        environment = str(request.query_params.get('environment') or '').strip() or None
        profile = get_or_none_active_profile(business=get_current_business(request), environment=environment)
        if profile is None:
            return Response({'detail': 'No active ZATCA integration profile found for this business.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(self.get_serializer(profile).data)

    @action(detail=False, methods=['get'], url_path='phase2-lane-setup')
    def phase2_lane_setup(self, request):
        return Response(build_phase2_lane_setup_report(), status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='onboarding-requirements')
    def onboarding_requirements(self, request):
        business = get_current_business(request)
        profile = _get_profile_for_phase2_action(request, business=business)
        return Response(build_phase2_onboarding_requirements(business=business, profile=profile), status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='readiness')
    def readiness(self, request, pk=None):
        profile = self.get_object()
        return Response(evaluate_phase2_readiness(profile=profile).as_dict(), status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='compliance-matrix')
    def compliance_matrix(self, request, pk=None):
        profile = self.get_object()
        return Response(
            build_phase2_compliance_matrix(business=profile.business, profile=profile),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='production-cutover')
    def production_cutover(self, request, pk=None):
        profile = self.get_object()
        return Response(
            build_production_cutover_readiness(business=profile.business, profile=profile),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='final-readiness')
    def final_readiness(self, request, pk=None):
        profile = self.get_object()
        return Response(
            build_final_compliance_readiness(business=profile.business, profile=profile),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='transport-health')
    def transport_health(self, request, pk=None):
        profile = self.get_object()
        window_days = int(request.query_params.get('window_days') or 7)
        return Response(
            build_transport_health(business=profile.business, profile=profile, window_days=window_days),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='production-safety-qa')
    def production_safety_qa(self, request, pk=None):
        profile = self.get_object()
        return Response(
            build_a2docs_production_safety_qa(business=profile.business, profile=profile),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='operations-center')
    def operations_center(self, request, pk=None):
        profile = self.get_object()
        window_days = int(request.query_params.get('window_days') or 7)
        limit = int(request.query_params.get('limit') or 10)
        return Response(
            build_phase2_operations_center(
                business=profile.business,
                profile=profile,
                window_days=window_days,
                limit=limit,
            ),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='notification-center')
    def notification_center(self, request, pk=None):
        profile = self.get_object()
        window_days = int(request.query_params.get('window_days') or 7)
        limit = int(request.query_params.get('limit') or 25)
        return Response(
            build_phase2_notification_center(
                business=profile.business,
                profile=profile,
                window_days=window_days,
                limit=limit,
            ),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='production-onboarding-readiness')
    def production_onboarding_readiness(self, request, pk=None):
        profile = self.get_object()
        data = build_production_onboarding_readiness(business=profile.business, profile=profile)
        policy = build_phase2_ui_access_policy(getattr(request, 'user', None)).as_dict()
        data['operator_ui_policy'] = policy
        data.setdefault('customer_ui_policy', {})['operator_role'] = policy.get('role')
        data.setdefault('customer_ui_policy', {})['technical_details_available'] = bool(policy.get('can_view_technical_details'))
        return Response(data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='official-testing-plan')
    def official_testing_plan(self, request, pk=None):
        profile = self.get_object()
        _block_production_testing_profile(profile, action_label='Official testing plan')
        document_id = str(request.query_params.get('document_id') or '').strip()
        document = None
        if document_id:
            document = get_object_or_404(Document, pk=document_id, business=profile.business)
        return Response(
            build_official_testing_plan(business=profile.business, profile=profile, document=document),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='official-testing-dossier-manifest')
    def official_testing_dossier_manifest(self, request, pk=None):
        profile = self.get_object()
        _block_production_testing_profile(profile, action_label='Official testing dossier')
        document_id = str(request.query_params.get('document_id') or '').strip()
        document = None
        if document_id:
            document = get_object_or_404(Document, pk=document_id, business=profile.business)
        return Response(
            build_official_testing_dossier_manifest(business=profile.business, profile=profile, document=document),
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get'], url_path='download-official-testing-dossier')
    def download_official_testing_dossier(self, request, pk=None):
        profile = self.get_object()
        _block_production_testing_profile(profile, action_label='Official testing dossier download')
        document_id = str(request.query_params.get('document_id') or '').strip()
        document = None
        if document_id:
            document = get_object_or_404(Document, pk=document_id, business=profile.business)
        dossier = build_official_testing_dossier(business=profile.business, profile=profile, document=document)
        response = HttpResponse(dossier.zip_bytes(), content_type='application/zip')
        response['Content-Disposition'] = f'attachment; filename="{official_testing_dossier_filename(business=profile.business, profile=profile)}"'
        return response

    @action(detail=True, methods=['post'], url_path='approve-production-cutover')
    def approve_production_cutover_action(self, request, pk=None):
        profile = self.get_object()
        _assert_manage_zatca_cutover(request, business=profile.business)
        approval, readiness = approve_production_cutover(
            business=profile.business,
            profile=profile,
            actor=getattr(request, 'user', None),
            confirmation=request.data.get('confirmation') or '',
            notes=request.data.get('notes') or '',
        )
        refreshed = build_production_cutover_readiness(business=profile.business, profile=profile)
        return Response({
            'success': True,
            'message': 'Production cutover approved. Production live submission is still protected by runtime and readiness gates.',
            'data': refreshed,
            'approval': ZatcaProductionCutoverApprovalSerializer(approval).data,
            'readiness_at_approval': readiness,
        }, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='revoke-production-cutover')
    def revoke_production_cutover_action(self, request, pk=None):
        profile = self.get_object()
        _assert_manage_zatca_cutover(request, business=profile.business)
        reason = str(request.data.get('reason') or '').strip()
        if not reason:
            raise ValidationError({'reason': 'A revocation reason is required for the production cutover audit trail.'})
        approval = revoke_production_cutover(
            business=profile.business,
            profile=profile,
            actor=getattr(request, 'user', None),
            reason=reason,
        )
        refreshed = build_production_cutover_readiness(business=profile.business, profile=profile)
        return Response({
            'success': approval is not None,
            'message': 'Production cutover approval revoked.' if approval is not None else 'No active production cutover approval was found.',
            'data': refreshed,
            'approval': ZatcaProductionCutoverApprovalSerializer(approval).data if approval is not None else None,
        }, status=status.HTTP_200_OK)


class ZatcaDocumentRecordViewSet(ZatcaAccessMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = ZatcaDocumentRecordSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        business = self._get_business()
        return ZatcaDocumentRecord.objects.filter(
            document__business=business
        ).select_related('document', 'business', 'document__definition')

    def _get_business(self):
        business = getattr(self.request, 'business', None)
        if business is not None:
            return business

        business = get_current_business(self.request)
        self.request.business = business
        return business

    @action(detail=False, methods=['get'], url_path=r'by-document/(?P<document_id>[^/.]+)')
    def by_document(self, request, document_id=None):
        business = self._get_business()
        document = get_object_or_404(Document, pk=document_id, business=business)
        record = get_record_for_document(document)
        if record is None:
            return Response({'detail': 'No ZATCA record exists for this document yet.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(self.get_serializer(record).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='evidence-manifest')
    def evidence_manifest(self, request, pk=None):
        record = self.get_object()
        decision = assert_phase2_evidence_access(user=request.user, business=self._get_business(), record=record)
        record_phase2_evidence_access(
            actor=request.user,
            action='zatca.phase2.evidence_manifest.viewed',
            record=record,
            request=request,
            payload={'access_policy': decision.as_dict()},
        )
        return Response(build_zatca_evidence_manifest(record), status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='download-evidence-pack')
    def download_evidence_pack(self, request, pk=None):
        record = self.get_object()
        decision = assert_phase2_evidence_access(user=request.user, business=self._get_business(), record=record)
        pack = build_zatca_evidence_pack(record)
        record_phase2_evidence_access(
            actor=request.user,
            action='zatca.phase2.evidence_pack.downloaded',
            record=record,
            request=request,
            payload={'access_policy': decision.as_dict(), 'file_count': len(pack.files)},
        )
        response = HttpResponse(pack.zip_bytes(), content_type='application/zip')
        response['Content-Disposition'] = f'attachment; filename="{evidence_pack_filename(record)}"'
        response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
        response['Pragma'] = 'no-cache'
        response['Expires'] = '0'
        response['X-Content-Type-Options'] = 'nosniff'
        return response

    @action(detail=True, methods=['get'], url_path='audit-trail')
    def audit_trail(self, request, pk=None):
        record = self.get_object()
        assert_phase2_evidence_access(user=request.user, business=self._get_business(), record=record)
        limit = int(request.query_params.get('limit') or 100)
        log_phase2_audit_event(
            actor=request.user,
            action='zatca.phase2.audit_trail.viewed',
            document=getattr(record, 'document', None),
            record=record,
            payload={'limit': limit},
            request=request,
        )
        return Response({
            'record_id': str(record.id),
            'document_id': str(record.document_id),
            'events': list_phase2_audit_events(record=record, limit=limit),
        }, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path=r'document-readiness/(?P<document_id>[^/.]+)')
    def document_readiness(self, request, document_id=None):
        business = self._get_business()
        document = get_object_or_404(Document, pk=document_id, business=business)
        profile = _get_profile_for_phase2_action(request, business=business)
        return Response(evaluate_phase2_readiness(profile=profile, document=document).as_dict(), status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path=r'production-submit-review/(?P<document_id>[^/.]+)')
    def production_submit_review(self, request, document_id=None):
        business = self._get_business()
        document = get_object_or_404(Document, pk=document_id, business=business)
        profile = _get_profile_for_phase2_action(request, business=business)
        if profile is None:
            raise ValidationError({'zatca': 'No production ZATCA profile was selected.'})
        review = build_production_pre_submit_review(
            business=business,
            profile=profile,
            document=document,
            actor=getattr(request, 'user', None),
        )
        return Response(review, status=status.HTTP_200_OK)

def _assert_phase2_submission_attempt_access(user):
    policy = build_phase2_ui_access_policy(user)
    if not policy.can_view_submission_attempts:
        raise PermissionDenied(
            'Submission-attempt diagnostics are restricted to authorized technical users.'
        )
    return policy


class ZatcaSubmissionAttemptViewSet(ZatcaAccessMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = ZatcaSubmissionAttemptSerializer
    permission_classes = [permissions.IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _assert_phase2_submission_attempt_access(getattr(request, 'user', None))

    def get_queryset(self):
        business = get_current_business(self.request)
        queryset = ZatcaSubmissionAttempt.objects.select_related('record', 'record__document', 'business').filter(business=business).order_by('-created_at')
        document_id = str(self.request.query_params.get('document_id') or '').strip()
        if document_id:
            queryset = queryset.filter(record__document_id=document_id)
        profile_id = str(self.request.query_params.get('profile_id') or '').strip()
        if profile_id:
            queryset = queryset.filter(record__integration_profile_id=profile_id)
        environment = str(self.request.query_params.get('environment') or '').strip()
        if environment:
            queryset = queryset.filter(record__integration_profile__environment=environment)
        return queryset



class ZatcaEGSSequenceViewSet(ZatcaAccessMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = ZatcaEGSSequenceSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        business = get_current_business(self.request)
        return ZatcaEGSSequence.objects.select_related('business', 'profile', 'latest_record').filter(business=business).order_by('profile__environment', 'profile__device_id')


class ZatcaReportingJobViewSet(ZatcaAccessMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = ZatcaReportingJobSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        business = get_current_business(self.request)
        queryset = ZatcaReportingJob.objects.select_related('business', 'record', 'record__document', 'last_attempt').filter(business=business).order_by('first_due_at', '-created_at')
        status_value = str(self.request.query_params.get('status') or '').strip()
        if status_value:
            queryset = queryset.filter(status=status_value)
        overdue = str(self.request.query_params.get('overdue') or '').strip().lower()
        if overdue in {'1', 'true', 'yes'}:
            from django.utils import timezone
            queryset = queryset.exclude(status='succeeded').filter(first_due_at__lte=timezone.now())
        return queryset


class ZatcaProductionCutoverApprovalViewSet(ZatcaAccessMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = ZatcaProductionCutoverApprovalSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        business = get_current_business(self.request)
        queryset = ZatcaProductionCutoverApproval.objects.select_related(
            'business', 'profile', 'approved_by', 'revoked_by'
        ).filter(business=business).order_by('-approved_at', '-created_at')
        profile_id = str(self.request.query_params.get('profile_id') or '').strip()
        if profile_id:
            queryset = queryset.filter(profile_id=profile_id)
        status_value = str(self.request.query_params.get('status') or '').strip()
        if status_value:
            queryset = queryset.filter(status=status_value)
        return queryset
