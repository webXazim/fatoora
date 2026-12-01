"""Real snapshot generation dates and correction SLA boundaries on PostgreSQL."""
from datetime import datetime, timedelta, timezone as tz
from decimal import Decimal
import json
import os
import subprocess
from urllib.parse import quote

import pytest
from django.apps import apps
from django.conf import settings
from django.utils import timezone
from apps.documents.enums import DocumentMode
from apps.documents.models import DocumentRelation
from apps.zatca.models import ZatcaDocumentRecord, ZatcaDocumentSnapshot, ZatcaIntegrationProfile
from tests.test_zatca_native_output_boundaries import output_test_binary


@pytest.mark.django_db(transaction=True, available_apps=[config.name for config in apps.get_app_configs()])
@pytest.mark.parametrize('case', ['today', 'old_date', 'future_date', 'delayed_transaction', 'replacement', 'duplicate_replacement', 'unlinked_replacement', 'wrong_unit', 'invalid_origin', 'usd', 'summary', 'summary_missing_buyer', 'summary_missing_end', 'summary_reversed', 'summary_future_end'])
def test_native_snapshot_timestamp_boundaries(output_test_binary, business, user, vat_document, seller_party, buyer_party, document_factory, case):
    now = timezone.now()
    today = now.astimezone(tz(timedelta(hours=3))).date()
    old = today-timedelta(days=2)
    origin = datetime.combine(old, datetime.min.time(), tz(timedelta(hours=3))).isoformat()
    for party in [seller_party, buyer_party]:
        party.vat_number = '300000000000003' if party == seller_party else '311111111111113'
        party.name_ar = 'شركة الاختبار'
        party.address = 'شارع الملك'
        party.city = 'الرياض'
        party.country = 'SA'
        party.save()
    business.vat_number = seller_party.vat_number
    business.save(update_fields=['vat_number'])
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment='simulation', is_active=True)
    replacement = case in ['replacement', 'duplicate_replacement', 'unlinked_replacement', 'wrong_unit', 'invalid_origin', 'usd', 'summary', 'summary_missing_buyer', 'summary_missing_end', 'summary_reversed', 'summary_future_end']
    issue = old if replacement or case == 'old_date' else today+timedelta(days=1) if case == 'future_date' else today
    payload = {'invoice_profile': 'simplified', 'items': [{'description': 'خدمات استشارية / Consulting', 'quantity': '1', 'unit_price': '100', 'vat_rate': '15', 'taxable_amount': '100', 'tax_amount': '15', 'net_amount': '115'}]}
    if case.startswith('summary'):
        payload['transaction_flags'] = {'summary': True}
        payload['supply_date'] = (today-timedelta(days=3)).isoformat()
        if case != 'summary_missing_end': payload['supply_end_date'] = (today-timedelta(days=1)).isoformat()
        if case == 'summary_reversed': payload['supply_end_date'] = (today-timedelta(days=4)).isoformat()
        if case == 'summary_future_end': payload['supply_end_date'] = (today+timedelta(days=1)).isoformat()
    metadata = {'zatca_profile_id': str(profile.id), 'invoice_profile': 'simplified'}
    if replacement:
        source_profile = ZatcaIntegrationProfile.objects.create(business=business, environment='sandbox') if case == 'wrong_unit' else profile
        original = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=source_profile,
            is_immutable=True, invoice_profile='simplified', compliance_status='phase2_rejected')
        ZatcaDocumentSnapshot.objects.create(business=business, document=vat_document, integration_profile=source_profile,
            environment=source_profile.environment, invoice_profile='simplified', is_locked=True,
            frozen_canonical_payload={'issue_date': old.isoformat(), 'issue_datetime': origin, 'reporting_origin': 'invalid' if case == 'invalid_origin' else origin})
        metadata['corrected_from_document_id'] = str(vat_document.id)
        metadata['corrected_from_zatca_record_id'] = str(original.id)
    if case == 'delayed_transaction': payload['transaction_completed_at'] = origin
    def make(number):
        doc = document_factory(business=business, created_by=user, definition=vat_document.definition, template_version=vat_document.template_version,
            seller_party=seller_party, buyer_party=buyer_party, document_number=number, issue_date=issue,
            input_payload=payload, normalized_payload=payload, metadata=metadata, total_amount='115')
        doc.document_mode = DocumentMode.ZATCA_PHASE2_SANDBOX
        if case == 'usd': doc.currency = 'USD'
        if case == 'summary_missing_buyer': doc.buyer_party = None
        doc.subtotal_amount = Decimal('100'); doc.tax_amount = Decimal('15'); doc.save()
        if replacement and case != 'unlinked_replacement':
            DocumentRelation.objects.create(from_document=doc, to_document=vat_document, relation_type='replaces', created_by=user)
        return doc
    document = make('TIME-001')
    duplicate = make('TIME-002') if case == 'duplicate_replacement' else None
    db = settings.DATABASES['default']; assert str(db['NAME']).startswith('test_')
    url = f"postgresql://{quote(str(db['USER']), safe='')}:{quote(str(db['PASSWORD']), safe='')}@{db['HOST']}:{db['PORT']}/{quote(str(db['NAME']), safe='')}"
    fixture = {'business_id': str(business.id), 'actor_id': user.id, 'profile_id': str(profile.id), 'document_id': str(document.id),
        'allowed': case in ['today', 'delayed_transaction', 'replacement', 'duplicate_replacement', 'summary'], 'expected_date': issue.isoformat(),
        'expected_error': 'SAR' if case == 'usd' else 'named buyer' if case == 'summary_missing_buyer' else 'start and end' if case == 'summary_missing_end' else 'on/after' if case == 'summary_reversed' else 'future' if case == 'summary_future_end' else 'Saudi date' if case in ['old_date', 'future_date'] else 'reporting origin' if case == 'invalid_origin' else 'same-unit',
        'expected_supply_end': payload.get('supply_end_date'), 'expected_origin': origin if replacement or case == 'delayed_transaction' else None, 'duplicate_document_id': str(duplicate.id) if duplicate else None}
    result = subprocess.run([output_test_binary, '--ignored', '--exact', 'phase2_qualification::postgres_snapshot_time_and_replacement_boundaries', '--nocapture'],
        env={**os.environ, 'ZATCA_QUALIFICATION_DATABASE_URL': url, 'ZATCA_TIME_FIXTURE': json.dumps(fixture)}, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stdout+result.stderr
