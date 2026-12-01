from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("engine", "0001_initial")]
    operations = [
        migrations.RunSQL(
            sql="DROP TABLE IF EXISTS generation_generationrequest CASCADE;",
            reverse_sql=migrations.RunSQL.noop,
        )
    ]
