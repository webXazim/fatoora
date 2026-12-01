from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("parties", "0004_rust_party_search_indexes"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="businessparty",
            name="accounting_customer",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="businessparty",
            name="accounting_supplier",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="businessparty",
            name="revision",
            field=models.PositiveBigIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="businessparty",
            name="updated_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="updated_business_parties", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="businessparty",
            name="archived_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="businessparty",
            name="archived_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="archived_business_parties", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name="businessparty",
            name="kind",
            field=models.CharField(choices=[("seller", "Seller"), ("buyer", "Buyer"), ("both", "Both"), ("directory", "Directory only")], db_index=True, default="both", max_length=16),
        ),
        migrations.AddIndex(
            model_name="businessparty",
            index=models.Index(fields=["business", "accounting_customer", "is_active"], name="party_acct_customer_idx"),
        ),
        migrations.AddIndex(
            model_name="businessparty",
            index=models.Index(fields=["business", "accounting_supplier", "is_active"], name="party_acct_supplier_idx"),
        ),
        migrations.AddConstraint(
            model_name="businessparty",
            constraint=models.CheckConstraint(condition=models.Q(revision__gte=1), name="party_revision_positive"),
        ),
    ]
