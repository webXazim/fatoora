from django.db import migrations


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("documents", "0018_rust_document_idempotency_index"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS documents_attachment_runtime_idem_uq
            ON documents_documentattachment (
                document_id,
                (metadata->>'upload_idempotency_key')
            )
            WHERE NULLIF(metadata->>'upload_idempotency_key', '') IS NOT NULL;
            """,
            reverse_sql="DROP INDEX CONCURRENTLY IF EXISTS documents_attachment_runtime_idem_uq;",
        ),
    ]
