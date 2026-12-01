from __future__ import annotations

from typing import Any

from apps.zatca.enums import ZatcaInvoiceKind, ZatcaInvoiceProfile, ZatcaSubmissionAction
from .rust_evidence import rust_attempts, successful_rust_attempts

def build_compliance_check_coverage(*, profile) -> dict[str, Any]:
    """Return ZATCA-required compliance scenarios for the CSR invoice type."""
    invoice_type = str((getattr(profile, 'metadata', None) or {}).get('csr_invoice_type') or '1100').strip()
    profiles: list[str] = []
    if invoice_type[:1] == '1':
        profiles.append(ZatcaInvoiceProfile.STANDARD)
    if invoice_type[1:2] == '1':
        profiles.append(ZatcaInvoiceProfile.SIMPLIFIED)
    if not profiles:
        profiles = [ZatcaInvoiceProfile.STANDARD, ZatcaInvoiceProfile.SIMPLIFIED]

    required = [
        (invoice_profile, invoice_kind)
        for invoice_profile in profiles
        for invoice_kind in (ZatcaInvoiceKind.INVOICE, ZatcaInvoiceKind.DEBIT_NOTE, ZatcaInvoiceKind.CREDIT_NOTE)
    ]
    covered = set(
        successful_rust_attempts(
            business=profile.business,
            profile=profile,
            action=ZatcaSubmissionAction.COMPLIANCE_CHECK,
        ).values_list('record__invoice_profile', 'record__invoice_kind')
    )
    latest = {}
    for attempt in rust_attempts(business=profile.business, profile=profile, action=ZatcaSubmissionAction.COMPLIANCE_CHECK).order_by('-created_at').values(
        'id', 'status', 'error_message', 'record__invoice_profile', 'record__invoice_kind', 'record__document_id',
    ):
        latest.setdefault((attempt['record__invoice_profile'], attempt['record__invoice_kind']), attempt)
    scenarios = [
        {
            'invoice_profile': invoice_profile,
            'invoice_kind': invoice_kind,
            'complete': (invoice_profile, invoice_kind) in covered,
            'state': 'passed' if (invoice_profile, invoice_kind) in covered else latest.get((invoice_profile, invoice_kind), {}).get('status', 'not_started'),
            'message': latest.get((invoice_profile, invoice_kind), {}).get('error_message', ''),
            'document_id': str(latest[(invoice_profile, invoice_kind)]['record__document_id']) if (invoice_profile, invoice_kind) in latest else '',
        }
        for invoice_profile, invoice_kind in required
    ]
    return {
        'invoice_type': invoice_type,
        'required': len(scenarios),
        'completed': sum(1 for scenario in scenarios if scenario['complete']),
        'complete': all(scenario['complete'] for scenario in scenarios),
        'scenarios': scenarios,
    }
