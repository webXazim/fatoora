from decimal import Decimal
from django.db import migrations


def yearly(monthly):
    return Decimal(round(monthly * 12 * 0.8) - 1)


def five_year(monthly):
    return Decimal(round(monthly * 60 * 0.55) - 1)


def seed_billing_cms(apps, schema_editor):
    BillingPageContent = apps.get_model("billing", "BillingPageContent")
    BillingIntervalOption = apps.get_model("billing", "BillingIntervalOption")
    BillingModeCard = apps.get_model("billing", "BillingModeCard")
    BillingSection = apps.get_model("billing", "BillingSection")
    BillingPolicyNote = apps.get_model("billing", "BillingPolicyNote")
    BillingPlan = apps.get_model("billing", "BillingPlan")
    BillingPlanPrice = apps.get_model("billing", "BillingPlanPrice")
    BillingPlanFeature = apps.get_model("billing", "BillingPlanFeature")

    page, _ = BillingPageContent.objects.get_or_create(
        site_key="default",
        defaults={
            "hero_badge": "All plans include all features",
            "title": "Affordable pricing for documents and ZATCA compliance",
            "subtitle": "Choose a plan based on your team size and compliance workflow. Every plan includes unlimited documents and the full feature set.",
            "is_active": True,
        },
    )

    for order, key, label, detail in [
        (10, "monthly", "Monthly", "Pay as you go"),
        (20, "yearly", "Yearly — Save 20%", "Billed annually"),
        (30, "five_year", "5-Year — Save 45%", "Long-term best value"),
    ]:
        BillingIntervalOption.objects.get_or_create(page=page, key=key, defaults={"label": label, "detail": detail, "display_order": order})

    for order, family, title, description in [
        (10, "general", "General Documents — editable & deletable", "Best for everyday business documents and flexible document workflows."),
        (20, "zatca", "ZATCA Compliance — audit-retained", "Compliance records are locked after XML / signing / submission begins."),
    ]:
        BillingModeCard.objects.get_or_create(page=page, family=family, defaults={"title": title, "description": description, "display_order": order})

    for order, family, title, subtitle in [
        (10, "general", "General Documents", "Unlimited business documents with full features included on every plan."),
        (20, "zatca", "ZATCA Compliance", "Unlimited Phase 2 documents with setup, XML, clearance, reporting, and compliance records included on every plan."),
    ]:
        BillingSection.objects.get_or_create(page=page, family=family, defaults={"title": title, "subtitle": subtitle, "display_order": order})

    for order, family, title, description in [
        (10, "general", "General mode documents can be edited or deleted.", "Built for everyday business flexibility."),
        (20, "zatca", "Compliance-mode records are locked after XML / signing / submission begins.", "Designed for audit integrity and ZATCA compliance."),
    ]:
        BillingPolicyNote.objects.get_or_create(page=page, family=family, defaults={"title": title, "description": description, "display_order": order})

    plans = [
        {
            "slug": "general-starter",
            "family": "general",
            "name": "General Starter",
            "description": "For a solo operator creating normal business documents.",
            "users_label": "1 user",
            "workspaces_label": "1 workspace",
            "documents_label": "Unlimited documents",
            "cta_label": "Choose Starter",
            "display_order": 10,
            "amount": 49,
            "max_users": 1,
            "max_workspaces": 1,
            "features": [
                "All general document types",
                "VAT invoice / credit note / debit note in General Mode",
                "All features included",
                "Editable & deletable documents",
                "PDF export",
            ],
        },
        {
            "slug": "general-team",
            "family": "general",
            "name": "General Team",
            "description": "For small teams managing customers, files, and exports.",
            "users_label": "5 users",
            "workspaces_label": "3 workspaces",
            "documents_label": "Unlimited documents",
            "cta_label": "Choose Team",
            "display_order": 20,
            "amount": 99,
            "max_users": 5,
            "max_workspaces": 3,
            "features": [
                "All general document types",
                "All features included",
                "Customer & vendor directory",
                "Files & exports",
                "Multi-user workspace",
            ],
        },
        {
            "slug": "zatca-starter",
            "family": "zatca",
            "name": "ZATCA Starter",
            "description": "For one workspace starting Phase 2 compliance.",
            "users_label": "1 user",
            "workspaces_label": "1 workspace",
            "documents_label": "Unlimited compliance documents",
            "cta_label": "Choose Starter",
            "display_order": 10,
            "amount": 99,
            "max_users": 1,
            "max_workspaces": 1,
            "features": [
                "Phase 2 setup & readiness",
                "XML + QR + validation",
                "B2B clearance & B2C reporting",
                "Submission history & tax reports",
                "All features included",
            ],
        },
        {
            "slug": "zatca-business",
            "family": "zatca",
            "name": "ZATCA Business",
            "badge": "Most Popular",
            "description": "For growing businesses running full Phase 2 workflows.",
            "users_label": "5 users",
            "workspaces_label": "3 workspaces",
            "documents_label": "Unlimited compliance documents",
            "cta_label": "Choose Business",
            "highlighted": True,
            "display_order": 20,
            "amount": 149,
            "max_users": 5,
            "max_workspaces": 3,
            "features": [
                "Phase 2 setup & readiness",
                "XML + QR + validation",
                "B2B clearance & B2C reporting",
                "Submission history & tax reports",
                "All features included",
            ],
        },
        {
            "slug": "zatca-growth",
            "family": "zatca",
            "name": "ZATCA Growth",
            "description": "For larger teams and multi-workspace compliance operations.",
            "users_label": "10 users",
            "workspaces_label": "10 workspaces",
            "documents_label": "Unlimited compliance documents",
            "cta_label": "Choose Growth",
            "display_order": 30,
            "amount": 199,
            "max_users": 10,
            "max_workspaces": 10,
            "features": [
                "Phase 2 setup & readiness",
                "XML + QR + validation",
                "B2B clearance & B2C reporting",
                "Submission history & tax reports",
                "All features included",
            ],
        },
    ]

    for plan_data in plans:
        features = plan_data.pop("features")
        amount = plan_data.pop("amount")
        plan, _ = BillingPlan.objects.get_or_create(
            slug=plan_data["slug"],
            defaults={
                **plan_data,
                "grants_general_documents": plan_data["family"] == "general",
                "grants_zatca_compliance": plan_data["family"] == "zatca",
                "is_active": True,
                "unlimited_documents": True,
            },
        )
        for order, interval, price, suffix, note in [
            (10, "monthly", Decimal(amount), "/ month", "Pay as you go"),
            (20, "yearly", yearly(amount), "/ year", "Billed annually"),
            (30, "five_year", five_year(amount), "/ 5 years", "Long-term best value"),
        ]:
            BillingPlanPrice.objects.get_or_create(plan=plan, interval=interval, defaults={"amount_sar": price, "suffix": suffix, "note": note, "display_order": order})
        for index, text in enumerate(features, start=1):
            BillingPlanFeature.objects.get_or_create(plan=plan, text=text, defaults={"display_order": index * 10})


def reverse_seed(apps, schema_editor):
    # Keep user-edited CMS data on reverse migrations.
    pass


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [migrations.RunPython(seed_billing_cms, reverse_seed)]
