from django.db import migrations


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("parties", "0003_rust_case_insensitive_party_code")]
    operations = [
        migrations.RunSQL(
            sql="CREATE EXTENSION IF NOT EXISTS pg_trgm",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            sql=(
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS parties_business_name_runtime_idx "
                "ON parties_businessparty (business_id, name, id)"
            ),
            reverse_sql="DROP INDEX CONCURRENTLY IF EXISTS parties_business_name_runtime_idx",
        ),
        migrations.RunSQL(
            sql=(
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS parties_business_updated_runtime_idx "
                "ON parties_businessparty (business_id, updated_at DESC, id DESC)"
            ),
            reverse_sql="DROP INDEX CONCURRENTLY IF EXISTS parties_business_updated_runtime_idx",
        ),
        migrations.RunSQL(
            sql=(
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS parties_business_search_trgm_idx "
                "ON parties_businessparty USING gin (("
                "COALESCE(name,'') || ' ' || COALESCE(name_ar,'') || ' ' || COALESCE(code,'') || ' ' || "
                "COALESCE(vat_number,'') || ' ' || COALESCE(email,'')"
                ") gin_trgm_ops)"
            ),
            reverse_sql="DROP INDEX CONCURRENTLY IF EXISTS parties_business_search_trgm_idx",
        ),
    ]
