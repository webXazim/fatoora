from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.zatca.enums import ZatcaEnvironment, ZatcaOnboardingStatus, ZatcaTransportMode
from apps.zatca.models import ZatcaEGSSequence, ZatcaIntegrationProfile, ZatcaOrchestrationRun
from apps.zatca.services.phase2.config import get_artifact_root


ACTIVE_STATES = {
    "queued",
    "reserving",
    "processing",
    "payload_ready",
    "finalizing",
    "transport_queued",
}


class Command(BaseCommand):
    help = (
        "Validate the authoritative Rust ZATCA compliance/orchestration runtime "
        "before Phase 2 workers are started."
    )

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true", help="Exit non-zero when orchestration is not ready.")

    def handle(self, *args, **options):
        if not bool(getattr(settings, "ZATCA_PHASE2_ENABLED", False)):
            self.stdout.write("ZATCA Phase 2 is disabled; authoritative Rust orchestration readiness check skipped.")
            return

        errors: list[str] = []
        warnings: list[str] = []

        artifact_root = get_artifact_root()
        try:
            artifact_root.mkdir(parents=True, exist_ok=True)
            runtime_root = artifact_root / "runtime"
            runtime_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            errors.append(f"ZATCA runtime artifact root is not writable ({exc})")

        profiles = ZatcaIntegrationProfile.objects.filter(
            is_active=True,
            phase2_enabled=True,
            transport_mode=ZatcaTransportMode.LIVE,
        )
        targeted = 0
        for profile in profiles.iterator():
            targeted += 1
            if (
                profile.environment == ZatcaEnvironment.PRODUCTION
                and profile.onboarding_status != ZatcaOnboardingStatus.ENABLED
            ):
                errors.append(f"profile={profile.id}: production profile onboarding is not enabled")

        now = timezone.now()
        expired = ZatcaEGSSequence.objects.filter(
            reservation_id__isnull=False,
            reservation_expires_at__isnull=False,
            reservation_expires_at__lte=now,
        ).select_related("profile")
        for sequence in expired.iterator():
            warnings.append(
                f"profile={sequence.profile_id}: expired EGS reservation {sequence.reservation_id}; "
                "the Rust orchestrator will recover only safe pre-hash reservations; hash-bearing reservations require manual review"
            )

        inconsistent_runs = (
            ZatcaOrchestrationRun.objects.filter(state__in=ACTIVE_STATES)
            .select_related("engine_job")
        )
        for run in inconsistent_runs.iterator():
            if run.engine_job.state in {"failed", "cancelled"} and run.state != "manual_review":
                errors.append(
                    f"orchestration_run={run.id}: active orchestration state {run.state!r} "
                    f"is inconsistent with terminal engine job state {run.engine_job.state!r}"
                )

        for warning in warnings:
            self.stderr.write(self.style.WARNING(warning))
        if errors:
            for error in errors:
                self.stderr.write(self.style.ERROR(error))
            message = f"Authoritative Rust ZATCA orchestration readiness failed with {len(errors)} issue(s)."
            if options["strict"]:
                raise CommandError(message)
            self.stderr.write(self.style.WARNING(message))
            return

        self.stdout.write(self.style.SUCCESS(
            f"Authoritative Rust ZATCA orchestration readiness passed for {targeted} targeted live profile(s)."
        ))
