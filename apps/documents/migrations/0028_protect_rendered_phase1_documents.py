from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0027_fatoora_document_catalog"),
        ("zatca", "0028_separate_simulation_queue"),
    ]

    operations = [
        migrations.RunSQL(
            """
            WITH final_output AS (
                SELECT document_id, MIN(created_at) AS first_generated_at
                FROM documents_documentartifact
                WHERE kind IN ('pdf', 'docx')
                  AND metadata->>'preview_only' IS DISTINCT FROM 'true'
                GROUP BY document_id
            )
            UPDATE documents_document AS document
            SET status = 'issued', is_locked = TRUE,
                issued_at = COALESCE(document.issued_at, final_output.first_generated_at),
                updated_at = NOW()
            FROM documents_documentdefinition AS definition, final_output
            WHERE definition.id = document.definition_id
              AND definition.code IN ('vat_invoice', 'credit_note', 'debit_note')
              AND final_output.document_id = document.id
              AND document.document_mode = 'general'
              AND document.status IN ('draft', 'pending_approval', 'approved', 'rejected')
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            """
            CREATE UNIQUE INDEX zatca_phase1_business_counter_unique
            ON zatca_zatcadocumentrecord (business_id, invoice_counter_value)
            WHERE phase_level = 'phase1' AND is_immutable AND invoice_counter_value > 0
            """,
            reverse_sql="DROP INDEX zatca_phase1_business_counter_unique",
        ),
    ]
