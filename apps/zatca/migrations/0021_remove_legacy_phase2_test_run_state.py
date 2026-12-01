from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("zatca", "0020_rust_authoritative_zatca_runtime"),
    ]

    operations = [
        migrations.DeleteModel(name="ZatcaPhase2TestRun"),
    ]
