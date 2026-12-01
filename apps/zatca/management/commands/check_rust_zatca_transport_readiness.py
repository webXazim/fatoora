from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.zatca.enums import ZatcaEnvironment, ZatcaTransportMode
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.config import get_artifact_root


class Command(BaseCommand):
    help = (
        "Validate Rust-owned ZATCA credential references and encrypted artifact "
        "envelopes without giving Django access to the encryption key."
    )

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true", help="Exit non-zero when any targeted profile is not ready.")

    def handle(self, *args, **options):
        if not bool(getattr(settings, "ZATCA_PHASE2_ENABLED", False)):
            self.stdout.write("ZATCA Phase 2 is disabled; credential-reference readiness skipped.")
            return

        profiles = ZatcaIntegrationProfile.objects.filter(
            is_active=True,
            phase2_enabled=True,
            transport_mode=ZatcaTransportMode.LIVE,
        ).order_by("business_id", "environment")
        secret_root = (get_artifact_root() / "_secrets").resolve()
        checked = 0
        errors: list[str] = []

        for profile in profiles.iterator():
            checked += 1
            production = profile.environment == ZatcaEnvironment.PRODUCTION
            refs = (
                ("csid", profile.production_csid_reference if production else profile.csid_reference),
                ("secret", profile.production_secret_reference if production else profile.secret_reference),
                ("private_key", profile.private_key_reference),
            )
            for label, reference in refs:
                reference = str(reference or "").strip()
                prefix = f"profile={profile.id} environment={profile.environment} credential={label}"
                if not reference.startswith("local:"):
                    errors.append(f"{prefix}: expected a Rust-owned local: credential reference")
                    continue
                relative = reference.split(":", 1)[1].strip().lstrip("/\\")
                if not relative:
                    errors.append(f"{prefix}: empty local reference")
                    continue
                try:
                    resolved = (secret_root / Path(relative)).resolve()
                    resolved.relative_to(secret_root)
                except (OSError, ValueError):
                    errors.append(f"{prefix}: credential reference escapes the secret root")
                    continue
                try:
                    stored = resolved.read_text(encoding="utf-8")
                    mode = resolved.stat().st_mode & 0o777
                except OSError as exc:
                    errors.append(f"{prefix}: encrypted artifact is unreadable ({exc})")
                    continue
                if not stored.startswith("enc:v1:"):
                    errors.append(f"{prefix}: expected an enc:v1 Rust-compatible encrypted envelope")
                if mode & 0o077:
                    errors.append(f"{prefix}: secret file permissions are too broad ({oct(mode)})")

        if errors:
            for error in errors:
                self.stderr.write(self.style.ERROR(error))
            message = f"Rust ZATCA credential-reference readiness failed: {len(errors)} issue(s) across {checked} targeted profile(s)."
            if options["strict"]:
                raise CommandError(message)
            self.stderr.write(self.style.WARNING(message))
            return

        self.stdout.write(self.style.SUCCESS(
            f"Rust ZATCA credential-reference readiness passed for {checked} targeted live profile(s); secret decryption remains worker-only."
        ))
