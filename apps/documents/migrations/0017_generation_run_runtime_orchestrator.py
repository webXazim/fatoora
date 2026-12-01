import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0001_initial"),
        ("documents", "0016_document_rust_read_indexes"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentgenerationrun",
            name="orchestrator",
            field=models.CharField(
                db_index=True,
                default="python",
                help_text="Runtime that owns this generation run (python or rust).",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="documentgenerationrun",
            name="renderer_contract_version",
            field=models.CharField(blank=True, max_length=32),
        ),
        migrations.AddField(
            model_name="documentgenerationrun",
            name="engine_job",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="generation_run",
                to="engine.enginejob",
            ),
        ),
    ]
