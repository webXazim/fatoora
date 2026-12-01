from django.db import migrations


def seed_accounting_roles(apps, schema_editor):
    Party = apps.get_model("parties", "BusinessParty")
    # Preserve the legacy UI interpretation as migration seed only. From
    # Upgrade 74 onward Accounting roles are independent from document/ZATCA
    # seller/buyer kind, preventing a supplier from accidentally becoming an
    # invoice seller identity.
    Party.objects.filter(kind__in=["buyer", "both"]).update(accounting_customer=True)
    Party.objects.filter(kind__in=["seller", "both"]).update(accounting_supplier=True)
    for party in Party.objects.filter(updated_by__isnull=True).only("id", "created_by_id"):
        if party.created_by_id:
            Party.objects.filter(pk=party.pk).update(updated_by_id=party.created_by_id)


class Migration(migrations.Migration):
    dependencies = [
        ("parties", "0006_accounting_supplier_reference_unique"),
    ]

    operations = [
        # Keep data writes in their own atomic migration. Django defers some
        # index DDL from 0005 until its schema editor exits; mixing this seed
        # into 0005 leaves PostgreSQL FK trigger events pending at that point.
        migrations.RunPython(seed_accounting_roles, migrations.RunPython.noop),
    ]
