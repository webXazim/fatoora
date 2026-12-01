from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from apps.zatca.models import (
    ZatcaExternalIntegration,
    ZatcaIntegrationAccessToken,
    ZatcaIntegrationAuditEvent,
    ZatcaIntegrationDelivery,
    ZatcaIntegrationWebhookAttempt,
)


MODELS = (
    ZatcaExternalIntegration,
    ZatcaIntegrationAccessToken,
    ZatcaIntegrationDelivery,
    ZatcaIntegrationWebhookAttempt,
    ZatcaIntegrationAuditEvent,
)


class Command(BaseCommand):
    help = "Fail deployment if the Rust ZATCA integrations API schema is not installed."

    def handle(self, *args, **options):
        if ("zatca", "0026_external_integrations_authority") not in MigrationRecorder(connection).applied_migrations():
            raise CommandError("ZATCA external integrations migration 0026 has not been applied.")

        with connection.cursor() as cursor:
            tables = set(connection.introspection.table_names(cursor))
            user_table = get_user_model()._meta.db_table
            if user_table != "accounts_user" or user_table not in tables:
                raise CommandError(f"Rust ZATCA integrations requires the accounts_user identity table; Django uses {user_table}.")
            for model in MODELS:
                table = model._meta.db_table
                if table not in tables:
                    raise CommandError(f"ZATCA integrations table is missing: {table}")
                columns = {description.name for description in connection.introspection.get_table_description(cursor, table)}
                missing = {field.column for field in model._meta.local_fields} - columns
                if missing:
                    raise CommandError(f"ZATCA integrations table {table} is missing columns: {', '.join(sorted(missing))}")
            cursor.execute(
                "SELECT i.id, u.username FROM zatca_zatcaexternalintegration i "
                "LEFT JOIN accounts_user u ON u.id = i.created_by_id WHERE FALSE"
            )
            cursor.execute(
                "SELECT a.id, u.username FROM zatca_zatcaintegrationauditevent a "
                "LEFT JOIN accounts_user u ON u.id = a.actor_id WHERE FALSE"
            )

        self.stdout.write(self.style.SUCCESS("ZATCA external integrations schema is ready."))
