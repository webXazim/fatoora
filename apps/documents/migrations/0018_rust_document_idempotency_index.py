from django.db import migrations


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("documents", "0017_generation_run_runtime_orchestrator"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS documents_runtime_create_idem_uq
            ON documents_document (business_id, (metadata->>'_runtime_create_idempotency_key'))
            WHERE NULLIF(metadata->>'_runtime_create_idempotency_key', '') IS NOT NULL;
            """,
            reverse_sql="DROP INDEX CONCURRENTLY IF EXISTS documents_runtime_create_idem_uq;",
        ),
    ]
