from django.db import migrations


def assert_no_case_insensitive_party_code_duplicates(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT business_id, lower(code) AS normalized_code, COUNT(*)
            FROM parties_businessparty
            WHERE business_id IS NOT NULL
            GROUP BY business_id, lower(code)
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
        duplicate = cursor.fetchone()
    if duplicate:
        business_id, code, count = duplicate
        raise RuntimeError(
            "Cannot add Rust party-code uniqueness index: "
            f"business {business_id} has {count} parties matching code '{code}' "
            "case-insensitively. Resolve the duplicate codes before deploying Upgrade 12."
        )


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("parties", "0002_remove_businessparty_unique_party_code_per_owner_and_more"),
    ]

    operations = [
        migrations.RunPython(
            assert_no_case_insensitive_party_code_duplicates,
            migrations.RunPython.noop,
        ),
        migrations.RunSQL(
            sql=(
                "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS "
                "parties_business_code_ci_uniq "
                "ON parties_businessparty (business_id, lower(code)) "
                "WHERE business_id IS NOT NULL"
            ),
            reverse_sql=(
                "DROP INDEX CONCURRENTLY IF EXISTS parties_business_code_ci_uniq"
            ),
        ),
    ]
