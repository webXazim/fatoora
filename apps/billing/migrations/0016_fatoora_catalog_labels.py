from django.db import migrations


def name_invoicing_products(apps, schema_editor):
    product = apps.get_model("billing", "BillingProduct")
    products = product.objects.using(schema_editor.connection.alias)
    products.filter(code="documents", name="Documents").update(
        name="ZATCA Phase 1", description="VAT invoices, credit notes and debit notes with QR codes and bilingual PDF output."
    )
    products.filter(code="zatca", name="ZATCA").update(
        name="ZATCA Phase 2", description="ZATCA onboarding, clearance, reporting and retained evidence."
    )


class Migration(migrations.Migration):
    dependencies = [("billing", "0015_bound_signup_trials_to_registration")]
    operations = [migrations.RunPython(name_invoicing_products, migrations.RunPython.noop)]
