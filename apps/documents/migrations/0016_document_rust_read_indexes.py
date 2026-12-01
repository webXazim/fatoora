from django.db import migrations, models


INDEXES = (
    models.Index(
        fields=["business", "-created_at", "-id"],
        name="documents_bus_created_cursor",
    ),
    models.Index(
        fields=["business", "status", "-created_at", "-id"],
        name="documents_bus_status_cursor",
    ),
    models.Index(
        fields=["business", "definition", "-created_at", "-id"],
        name="documents_bus_def_cursor",
    ),
)


def create_indexes(apps, schema_editor):
    Document = apps.get_model("documents", "Document")
    if schema_editor.connection.vendor == "postgresql":
        table = schema_editor.quote_name(Document._meta.db_table)
        schema_editor.execute(
            f'CREATE INDEX CONCURRENTLY IF NOT EXISTS "documents_bus_created_cursor" '
            f'ON {table} ("business_id", "created_at" DESC, "id" DESC)'
        )
        schema_editor.execute(
            f'CREATE INDEX CONCURRENTLY IF NOT EXISTS "documents_bus_status_cursor" '
            f'ON {table} ("business_id", "status", "created_at" DESC, "id" DESC)'
        )
        schema_editor.execute(
            f'CREATE INDEX CONCURRENTLY IF NOT EXISTS "documents_bus_def_cursor" '
            f'ON {table} ("business_id", "definition_id", "created_at" DESC, "id" DESC)'
        )
        return

    for index in INDEXES:
        schema_editor.add_index(Document, index)


def drop_indexes(apps, schema_editor):
    Document = apps.get_model("documents", "Document")
    if schema_editor.connection.vendor == "postgresql":
        for name in (
            "documents_bus_created_cursor",
            "documents_bus_status_cursor",
            "documents_bus_def_cursor",
        ):
            schema_editor.execute(f'DROP INDEX CONCURRENTLY IF EXISTS "{name}"')
        return

    for index in reversed(INDEXES):
        schema_editor.remove_index(Document, index)


class Migration(migrations.Migration):
    # PostgreSQL concurrent index creation cannot run inside a transaction.
    atomic = False

    dependencies = [
        ("documents", "0015_rename_documents_d_busines_66c2a4_idx_documents_d_busines_e7de11_idx"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(create_indexes, reverse_code=drop_indexes),
            ],
            state_operations=[
                migrations.AddIndex(model_name="document", index=INDEXES[0]),
                migrations.AddIndex(model_name="document", index=INDEXES[1]),
                migrations.AddIndex(model_name="document", index=INDEXES[2]),
            ],
        ),
    ]
