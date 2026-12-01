from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount, Document
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.official_testing_dossier import (
    build_official_testing_dossier,
    official_testing_dossier_filename,
)
from apps.zatca.services.shared.helpers import serialize_json_safe


class Command(BaseCommand):
    help = 'Export a ZIP dossier with ZATCA Phase 2 final readiness, testing plan, transport health, test runs, and evidence records.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', required=True, help='BusinessAccount UUID.')
        parser.add_argument('--profile-id', default='', help='ZATCA integration profile UUID. Defaults to active profile for the business.')
        parser.add_argument('--document-id', default='', help='Optional preferred Phase 2 document UUID used in the testing plan.')
        parser.add_argument('--output-dir', default='zatca_dossiers', help='Directory where the ZIP dossier will be written.')
        parser.add_argument('--manifest-json', action='store_true', help='Print the dossier manifest JSON to stdout after export.')
        parser.add_argument('--fail-on-blocked', action='store_true', help='Exit non-zero when final readiness still has blocking failures.')

    def handle(self, *args, **options):
        try:
            business = BusinessAccount.objects.get(pk=options['business_id'])
        except BusinessAccount.DoesNotExist as exc:
            raise CommandError('Business was not found.') from exc

        profile = None
        profile_id = str(options.get('profile_id') or '').strip()
        if profile_id:
            try:
                profile = ZatcaIntegrationProfile.objects.get(pk=profile_id, business=business)
            except ZatcaIntegrationProfile.DoesNotExist as exc:
                raise CommandError('ZATCA profile was not found for this business.') from exc
        else:
            profile = business.zatca_integration_profiles.filter(is_active=True).order_by('-updated_at', '-created_at').first()

        if profile is None:
            raise CommandError('No active ZATCA integration profile was found for this business.')

        document = None
        document_id = str(options.get('document_id') or '').strip()
        if document_id:
            try:
                document = Document.objects.get(pk=document_id, business=business)
            except Document.DoesNotExist as exc:
                raise CommandError('Document was not found for this business.') from exc

        dossier = build_official_testing_dossier(business=business, profile=profile, document=document)
        output_dir = Path(options.get('output_dir') or 'zatca_dossiers')
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = official_testing_dossier_filename(business=business, profile=profile)
        output_path = output_dir / filename
        output_path.write_bytes(dossier.zip_bytes())

        manifest = dossier.manifest()
        self.stdout.write(self.style.SUCCESS(f'Exported ZATCA official testing dossier: {output_path}'))
        self.stdout.write(f"Status: {manifest.get('status')} | blockers: {manifest.get('blocking_failures')} | evidence records: {manifest.get('evidence_record_count')}")

        if options.get('manifest_json'):
            self.stdout.write(json.dumps(serialize_json_safe(manifest), indent=2, ensure_ascii=False))

        if options.get('fail_on_blocked') and int(manifest.get('blocking_failures') or 0) > 0:
            raise CommandError('Official testing dossier exported, but final readiness still has blocking failures.')
