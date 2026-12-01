from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("zatca", "0026_external_integrations_authority"),
    ]

    operations = [
        migrations.RenameIndex(
            model_name="zatcaissuingbranch",
            old_name="zatca_branch_business_status_idx",
            new_name="zatca_branch_biz_status_ix",
        ),
        migrations.RenameIndex(
            model_name="zatcaissuingbranch",
            old_name="zatca_branch_business_default_idx",
            new_name="zatca_branch_biz_default_ix",
        ),
        migrations.RenameIndex(
            model_name="zatcaexternalintegration",
            old_name="zatca_extint_business_status_idx",
            new_name="zatca_extint_biz_status_ix",
        ),
        migrations.RenameIndex(
            model_name="zatcaexternalintegration",
            old_name="zatca_extint_business_branch_idx",
            new_name="zatca_extint_biz_branch_ix",
        ),
        migrations.RenameIndex(
            model_name="zatcaintegrationaccesstoken",
            old_name="zatca_exttok_integration_exp_idx",
            new_name="zatca_exttok_integ_exp_ix",
        ),
        migrations.RenameIndex(
            model_name="zatcaintegrationdelivery",
            old_name="zatca_extdelivery_integration_idx",
            new_name="zatca_extdeliv_integ_ix",
        ),
        migrations.RenameIndex(
            model_name="zatcaintegrationwebhookattempt",
            old_name="zatca_webhook_delivery_attempt_idx",
            new_name="zatca_wh_deliv_attempt_ix",
        ),
        migrations.RenameIndex(
            model_name="zatcaintegrationauditevent",
            old_name="zatca_extaudit_business_created_idx",
            new_name="zatca_extaud_biz_created_ix",
        ),
        migrations.RenameIndex(
            model_name="zatcaintegrationauditevent",
            old_name="zatca_extaudit_integration_created_idx",
            new_name="zatca_extaud_int_created_ix",
        ),
    ]
