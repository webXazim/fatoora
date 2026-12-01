from __future__ import annotations

from apps.zatca.enums import ZatcaEnvironment, ZatcaTransportMode
from apps.zatca.services.phase2.compliance_matrix import build_phase2_compliance_matrix
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness


def build_phase2_onboarding_requirements(*, business=None, profile=None) -> dict:
    business = business or getattr(profile, 'business', None)
    metadata = getattr(profile, 'metadata', None) or {}

    payload = {
        'overview': {
            'purpose': 'Collect the credentials and taxpayer metadata required for ZATCA Phase 2 sandbox onboarding and controlled invoice submission.',
            'recommended_environment': ZatcaEnvironment.SANDBOX,
            'recommended_transport_mode': ZatcaTransportMode.LIVE,
        },
        'business_fields': [
            {'key': 'name', 'label': 'Business display name', 'value': getattr(business, 'name', '') or '', 'required': True},
            {'key': 'legal_name', 'label': 'Legal name', 'value': getattr(business, 'legal_name', '') or '', 'required': True},
            {'key': 'vat_number', 'label': 'VAT number', 'value': getattr(business, 'vat_number', '') or '', 'required': True},
            {'key': 'commercial_registration_number', 'label': 'Commercial registration number', 'value': getattr(business, 'commercial_registration_number', '') or '', 'required': True},
            {'key': 'timezone', 'label': 'Timezone', 'value': getattr(business, 'timezone', '') or '', 'required': True},
        ],
        'profile_fields': [
            {'key': 'solution_name', 'label': 'Solution name', 'value': getattr(profile, 'solution_name', '') or '', 'required': True},
            {'key': 'device_id', 'label': 'Device / EGS unit id', 'value': getattr(profile, 'device_id', '') or '', 'required': True},
            {'key': 'environment', 'label': 'Environment', 'value': getattr(profile, 'environment', ZatcaEnvironment.SANDBOX) if profile else ZatcaEnvironment.SANDBOX, 'required': True},
            {'key': 'transport_mode', 'label': 'Transport mode', 'value': getattr(profile, 'transport_mode', ZatcaTransportMode.LIVE) if profile else ZatcaTransportMode.LIVE, 'required': True},
            {'key': 'phase2_enabled', 'label': 'Phase 2 enabled', 'value': bool(getattr(profile, 'phase2_enabled', False)), 'required': True},
        ],
        'credential_references': [
            {'key': 'csid_reference', 'label': 'Compliance CSID reference', 'configured': bool(getattr(profile, 'csid_reference', ''))},
            {'key': 'secret_reference', 'label': 'Compliance secret reference', 'configured': bool(getattr(profile, 'secret_reference', ''))},
            {'key': 'production_csid_reference', 'label': 'Production CSID reference', 'configured': bool(getattr(profile, 'production_csid_reference', ''))},
            {'key': 'production_secret_reference', 'label': 'Production secret reference', 'configured': bool(getattr(profile, 'production_secret_reference', ''))},
            {'key': 'production_certificate_reference', 'label': 'Production certificate reference', 'configured': bool(getattr(profile, 'production_certificate_reference', ''))},
            {'key': 'certificate_reference', 'label': 'Certificate reference', 'configured': bool(getattr(profile, 'certificate_reference', ''))},
            {'key': 'private_key_reference', 'label': 'Private key reference', 'configured': bool(getattr(profile, 'private_key_reference', ''))},
            {'key': 'private_key_password_reference', 'label': 'Private key password reference', 'configured': bool(getattr(profile, 'private_key_password_reference', ''))},
            {'key': 'csr_reference', 'label': 'CSR reference', 'configured': bool(getattr(profile, 'csr_reference', ''))},
        ],
        'metadata_fields': [
            {'key': 'common_name', 'label': 'CSR common name', 'value': metadata.get('common_name', ''), 'required': False},
            {'key': 'branch_name', 'label': 'Branch name', 'value': metadata.get('branch_name', ''), 'required': False},
            {'key': 'branch_industry', 'label': 'Branch industry', 'value': metadata.get('branch_industry', ''), 'required': False},
            {'key': 'country_code', 'label': 'Country code', 'value': metadata.get('country_code', 'SA'), 'required': False},
            {'key': 'business_category', 'label': 'Business category', 'value': metadata.get('business_category', ''), 'required': False},
            {'key': 'street_name', 'label': 'Street name', 'value': metadata.get('street_name', ''), 'required': False},
            {'key': 'building_number', 'label': 'Building number', 'value': metadata.get('building_number', ''), 'required': False},
            {'key': 'plot_identification', 'label': 'Plot identification', 'value': metadata.get('plot_identification', ''), 'required': False},
            {'key': 'city_subdivision_name', 'label': 'District / subdivision', 'value': metadata.get('city_subdivision_name', ''), 'required': False},
            {'key': 'city_name', 'label': 'City name', 'value': metadata.get('city_name', ''), 'required': False},
            {'key': 'postal_zone', 'label': 'Postal zone', 'value': metadata.get('postal_zone', ''), 'required': False},
            {'key': 'company_id', 'label': 'Company id override', 'value': metadata.get('company_id', ''), 'required': False},
            {'key': 'otp', 'label': 'Sandbox OTP', 'value': metadata.get('otp', ''), 'required': False, 'sensitive': True},
        ],
        'submission_flow': [
            'Create or update the integration profile for the selected business.',
            'Store secret references in environment-backed secret variables, not raw plaintext in the database.',
            'Run readiness checks until there are no blocking errors.',
            'Generate a supported tax document that is ZATCA ready.',
            'Run compliance checks for the document types covered by the EGS.',
            'Request Production CSID after compliance checks, then use the document Phase 2 submit endpoint for clearance or reporting.',
        ],
        'readiness': evaluate_phase2_readiness(profile=profile).as_dict() if profile else None,
        'compliance_matrix': build_phase2_compliance_matrix(business=business, profile=profile) if business and profile else None,

    }

    payload['business_requirements'] = payload['business_fields']
    payload['profile_requirements'] = payload['profile_fields']
    payload['credential_requirements'] = [
        {**item, 'required': item['key'] in {'csid_reference', 'secret_reference', 'certificate_reference', 'private_key_reference', 'production_csid_reference', 'production_secret_reference'}, 'help_text': 'Configured' if item.get('configured') else 'Not configured yet'}
        for item in payload['credential_references']
    ]
    return payload
