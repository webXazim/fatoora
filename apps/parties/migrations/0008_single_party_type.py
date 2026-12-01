from django.db import migrations, models


def normalize_single_party_type(apps, schema_editor):
    Party = apps.get_model("parties", "BusinessParty")

    for party in Party.objects.all().iterator():
        # Customer wins for ambiguous legacy `both` rows; explicit supplier-only
        # and seller/directory rows remain suppliers. Historical documents keep
        # their captured party snapshots.
        if party.accounting_customer:
            customer = True
        elif party.accounting_supplier:
            customer = False
        else:
            customer = party.kind not in {"seller", "directory"}

        if party.kind == "both":
            next_kind = "buyer" if customer else "seller"
        elif party.kind in {"seller", "buyer", "directory"}:
            next_kind = party.kind
        else:
            next_kind = "buyer" if customer else "directory"
        if party.is_default and next_kind != party.kind:
            default_conflict = Party.objects.filter(
                business_id=party.business_id,
                kind=next_kind,
                is_default=True,
            ).exclude(pk=party.pk).exists()
            if default_conflict:
                party.is_default = False

        arabic_name = (party.legal_name_ar or party.name_ar or "").strip()
        party.accounting_customer = customer
        party.accounting_supplier = not customer
        party.kind = next_kind
        party.legal_name_ar = arabic_name
        party.name_ar = arabic_name
        party.save(update_fields=[
            "accounting_customer",
            "accounting_supplier",
            "kind",
            "legal_name_ar",
            "name_ar",
            "is_default",
        ])


class Migration(migrations.Migration):
    dependencies = [
        ("parties", "0007_seed_accounting_roles"),
    ]

    operations = [
        migrations.RunPython(normalize_single_party_type, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="businessparty",
            name="kind",
            field=models.CharField(
                choices=[
                    ("seller", "Seller"),
                    ("buyer", "Buyer"),
                    ("directory", "Directory only"),
                ],
                db_index=True,
                default="buyer",
                max_length=16,
            ),
        ),
        migrations.AddConstraint(
            model_name="businessparty",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(accounting_customer=True, accounting_supplier=False)
                    | models.Q(accounting_customer=False, accounting_supplier=True)
                ),
                name="party_exactly_one_accounting_role",
            ),
        ),
    ]
