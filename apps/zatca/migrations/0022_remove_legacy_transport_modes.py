from django.db import migrations, models


def normalize_rust_transport(apps, schema_editor):
    Profile = apps.get_model('zatca', 'ZatcaIntegrationProfile')

    # Manual profiles already contain normal profile/configuration state. Upgrade
    # 09 removes the manual execution lane, so enabled manual profiles move to
    # the Rust live path. Production external calls remain independently blocked
    # by runtime/cutover safety controls until explicitly approved.
    Profile.objects.filter(
        phase2_enabled=True,
        transport_mode='manual',
    ).update(transport_mode='live')

    # The retired "simulated" lane could contain locally fabricated credentials
    # from the old Python testing workflow. Never turn those into live credentials
    # automatically. Disable them and require real sandbox/simulation onboarding
    # through Rust + the ZATCA API.
    Profile.objects.filter(transport_mode='simulated').update(
        transport_mode='disabled',
        onboarding_status='not_started',
        last_error=(
            'Legacy local-simulation transport was retired by Upgrade 09. '
            'Re-onboard this EGS through the authoritative Rust sandbox/simulation runtime.'
        ),
    )


class Migration(migrations.Migration):
    dependencies = [('zatca', '0021_remove_legacy_phase2_test_run_state')]
    operations = [
        migrations.RunPython(normalize_rust_transport, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='zatcaintegrationprofile',
            name='transport_mode',
            field=models.CharField(
                choices=[('disabled', 'Disabled'), ('live', 'Live (Rust runtime)')],
                default='disabled',
                max_length=16,
            ),
        ),
    ]
