"""Exercise the real Rust API permission, idempotency and outage handlers."""
import base64
import json
import os
from pathlib import Path
import subprocess
from datetime import timedelta
from urllib.parse import quote

import pytest
from django.apps import apps
from django.conf import settings
from django.utils import timezone
from apps.billing.models import BillingAccount, BillingOperatingPlan, BillingAccountSubscription, BillingProduct, BillingSubscriptionProduct, BillingBusinessProductAssignment
from apps.business_access.models import BusinessPermission
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile


@pytest.fixture(scope='session')
def outage_test_binary():
    result = subprocess.run(['cargo', 'test', '--offline', '--locked', '-p', 'docgen-runtime-api', '--no-run', '--message-format=json'],
        cwd=Path(settings.BASE_DIR) / 'rust', capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stderr[-6000:]
    return next(item['executable'] for line in result.stdout.splitlines() if line.startswith('{')
        for item in [json.loads(line)] if item.get('reason') == 'compiler-artifact' and item.get('executable')
        and item.get('target', {}).get('name') == 'docgen-runtime-api')


@pytest.mark.django_db(transaction=True, available_apps=[config.name for config in apps.get_app_configs()])
def test_native_outage_handlers(outage_test_binary, business, user, other_user, business_factory, vat_document):
    account = BillingAccount.objects.create(owner=user)
    plan = BillingOperatingPlan.objects.create(code='qualification', name='Qualification')
    subscription = BillingAccountSubscription.objects.create(billing_account=account, plan=plan)
    product, _ = BillingProduct.objects.get_or_create(code='zatca', defaults={'name': 'ZATCA'})
    subscribed = BillingSubscriptionProduct.objects.create(subscription=subscription, product=product)
    BillingBusinessProductAssignment.objects.create(subscription_product=subscribed, business=business)
    for permission in ['zatca.view', 'zatca.evidence.manage', 'zatca.alerts.acknowledge']:
        BusinessPermission.objects.get_or_create(code=permission, defaults={'module': 'zatca', 'label': permission})
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment='simulation')
    pending = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=profile, compliance_status='phase2_rejected')
    production = ZatcaIntegrationProfile.objects.create(business=business, environment='production', certificate_expires_at=timezone.now()+timedelta(days=5))
    foreign = ZatcaIntegrationProfile.objects.create(business=business_factory(owner=other_user), environment='simulation')
    db = settings.DATABASES['default']
    assert str(db['NAME']).startswith('test_')
    url = f"postgresql://{quote(str(db['USER']), safe='')}:{quote(str(db['PASSWORD']), safe='')}@{db['HOST']}:{db['PORT']}/{quote(str(db['NAME']), safe='')}"
    env = {**os.environ, 'ZATCA_QUALIFICATION_DATABASE_URL': url, 'RUST_DELIVERY_SIGNING_KEY': base64.urlsafe_b64encode(b'qualification-only-signing-key-00').decode().rstrip('='),
        'ZATCA_OUTAGE_FIXTURE': json.dumps({'business_id': str(business.id), 'actor_id': user.pk, 'other_actor_id': other_user.pk,
            'profile_id': str(profile.id), 'foreign_profile_id': str(foreign.id), 'production_profile_id': str(production.id), 'pending_record_id': str(pending.id)})}
    result = subprocess.run([outage_test_binary, '--ignored', '--exact', 'zatca_outages_qualification::postgres_outage_handlers_preserve_order_scope_and_replay', '--nocapture'],
        env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
