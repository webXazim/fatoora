from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("documents", "0020_authoritative_runtime_definitions")]

    operations = [
        migrations.AddField(
            model_name="businessaccount",
            name="profile_revision",
            field=models.PositiveBigIntegerField(default=1, editable=False),
        ),
    ]
