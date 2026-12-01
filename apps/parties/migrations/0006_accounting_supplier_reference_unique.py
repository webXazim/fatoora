from django.db import migrations


SUPPLIER_REFERENCE_UNIQUE_SQL = r"""
CREATE UNIQUE INDEX IF NOT EXISTS party_acct_supplier_ref_ci_active_uq
ON parties_businessparty (
    business_id,
    lower(btrim(metadata->>'supplier_reference'))
)
WHERE accounting_supplier
  AND is_active
  AND btrim(COALESCE(metadata->>'supplier_reference', '')) <> '';
"""


class Migration(migrations.Migration):
    dependencies = [
        ("parties", "0005_accounting_party_authority"),
    ]

    operations = [
        migrations.RunSQL(
            sql=SUPPLIER_REFERENCE_UNIQUE_SQL,
            reverse_sql="DROP INDEX IF EXISTS party_acct_supplier_ref_ci_active_uq;",
        ),
    ]
