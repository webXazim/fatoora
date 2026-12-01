# Generated for billing plan deactivate/reactivate lifecycle.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0002_seed_default_billing_cms"),
    ]

    operations = [
        migrations.AddField(
            model_name="billingsubscription",
            name="billing_interval",
            field=models.CharField(
                choices=[("monthly", "Monthly"), ("yearly", "Yearly"), ("five_year", "5-Year")],
                default="monthly",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="billingsubscription",
            name="general_access_active",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="billingsubscription",
            name="zatca_access_active",
            field=models.BooleanField(default=True),
        ),
    ]
