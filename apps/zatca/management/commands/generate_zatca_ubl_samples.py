from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.zatca.services.phase2.ubl_samples import build_all_sample_payloads
from apps.zatca.services.phase2.ubl_validation import validate_payload_ubl_xml


class Command(BaseCommand):
    help = 'Generate local UBL 2.1 ZATCA XML smoke-test samples for all required invoice/note scenarios.'

    def add_arguments(self, parser):
        parser.add_argument('--output-dir', default='zatca_ubl_samples', help='Directory where sample XML files are written.')
        parser.add_argument('--fail-on-error', action='store_true', help='Raise CommandError if any generated sample fails local guardrails.')

    def handle(self, *args, **options):
        output_dir = Path(options['output_dir']).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        failures: list[str] = []

        for index, (key, payload) in enumerate(build_all_sample_payloads(), start=1):
            result = validate_payload_ubl_xml(
                payload,
                previous_invoice_hash='',
                invoice_counter_value=index,
                qr_base64='',
            )
            path = output_dir / f'{key}.xml'
            path.write_text(result.xml_content, encoding='utf-8')
            status = 'PASS' if result.ok else 'FAIL'
            self.stdout.write(f'{status} {key}: {path}')
            if not result.ok:
                failures.append(key)
                if result.payload_errors:
                    self.stdout.write(f'  payload_errors={result.payload_errors}')
                if result.structure_errors:
                    self.stdout.write(f'  structure_errors={result.structure_errors}')

        self.stdout.write(f'Wrote {len(build_all_sample_payloads())} sample XML file(s) to {output_dir}')
        if failures and options['fail_on_error']:
            raise CommandError(f'{len(failures)} UBL sample(s) failed local guardrails: {", ".join(failures)}')
