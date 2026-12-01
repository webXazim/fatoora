from __future__ import annotations

from apps.zatca.enums import ZatcaEnvironment, ZatcaTransportMode


def normalize_secret_reference(reference: str) -> str:
    """Normalize an opaque Rust-owned credential reference for comparisons.

    Django never resolves or decrypts the referenced credential. The
    authoritative Rust ZATCA workers own secret storage and decryption.
    """
    return str(reference or "").strip().lower()


def build_profile_credential_isolation_issues(profile) -> list[dict[str, str]]:
    environment = str(getattr(profile, "environment", "") or "").strip()
    transport_mode = str(getattr(profile, "transport_mode", "") or "").strip()
    production_live = environment == ZatcaEnvironment.PRODUCTION and transport_mode == ZatcaTransportMode.LIVE
    issues: list[dict[str, str]] = []

    production_refs = {
        "production_csid_reference": normalize_secret_reference(getattr(profile, "production_csid_reference", "")),
        "production_secret_reference": normalize_secret_reference(getattr(profile, "production_secret_reference", "")),
    }
    compliance_refs = {
        "csid_reference": normalize_secret_reference(getattr(profile, "csid_reference", "")),
        "secret_reference": normalize_secret_reference(getattr(profile, "secret_reference", "")),
    }

    # The Rust runtime deliberately supports only encrypted local: references;
    # environment-variable secret references were a migration-era Python path.
    for field_name in (
        "csid_reference", "secret_reference", "certificate_reference",
        "private_key_reference", "private_key_password_reference", "csr_reference",
        "production_csid_reference", "production_secret_reference",
        "production_certificate_reference",
    ):
        value = normalize_secret_reference(getattr(profile, field_name, ""))
        if value and not value.startswith("local:"):
            issues.append({
                "kind": "non_local_rust_credential_reference",
                "field": field_name,
                "message": f"{field_name} must use a Rust-owned encrypted local: reference.",
            })

    # "Production CSID" is ZATCA's post-compliance API name in every
    # environment. Simulation and sandbox issue their own test invoice CSIDs.
    # The field name alone does not make a credential a production credential.
    if production_live:
        for field_name, normalized in production_refs.items():
            if not normalized:
                issues.append({
                    "kind": "missing_production_credential_reference",
                    "field": field_name,
                    "message": "Production live profiles require production CSID and secret references.",
                })

        comparisons = (
            ("production_csid_reference", production_refs["production_csid_reference"], "csid_reference", compliance_refs["csid_reference"]),
            ("production_secret_reference", production_refs["production_secret_reference"], "secret_reference", compliance_refs["secret_reference"]),
        )
        for production_field, production_ref, compliance_field, compliance_ref in comparisons:
            if production_ref and compliance_ref and production_ref == compliance_ref:
                issues.append({
                    "kind": "production_credential_reuses_compliance_reference",
                    "field": production_field,
                    "conflicts_with": compliance_field,
                    "message": "Production live credentials must not reuse compliance/sandbox credential references.",
                })

        unsafe_tokens = ("sandbox", "simulation", "developer", "mock")
        for field_name, normalized in production_refs.items():
            if normalized and any(token in normalized for token in unsafe_tokens):
                issues.append({
                    "kind": "production_credential_reference_looks_non_production",
                    "field": field_name,
                    "message": "Production credential reference name looks like sandbox/simulation/mock material.",
                })

    if transport_mode == ZatcaTransportMode.LIVE and not production_live:
        for invoice_field, compliance_field in (("production_csid_reference", "csid_reference"), ("production_secret_reference", "secret_reference")):
            if production_refs[invoice_field] and production_refs[invoice_field] == compliance_refs[compliance_field]:
                issues.append({'kind': 'invoice_credential_reuses_compliance_reference', 'field': invoice_field,
                    'message': 'Invoice and compliance credentials must be distinct within the selected test environment.'})
    if getattr(profile, 'pk', None) and getattr(profile, 'business_id', None):
        from apps.zatca.models import ZatcaIntegrationProfile
        from django.db.models import Q
        all_refs = {**compliance_refs, **production_refs}
        for field_name, reference in all_refs.items():
            if not reference:
                continue
            conflict = Q()
            for other_field in all_refs:
                conflict |= Q(**{f'{other_field}__iexact': reference})
            if ZatcaIntegrationProfile.objects.filter(business_id=profile.business_id).exclude(environment=environment).filter(conflict).exists():
                issues.append({'kind': 'cross_environment_credential_reference', 'field': field_name,
                    'message': 'Credential references cannot be reused across sandbox, simulation and production.'})
    return issues
