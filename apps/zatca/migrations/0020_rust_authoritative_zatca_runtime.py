from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("zatca", "0019_rust_orchestration_contract")]
    operations = [
        migrations.RenameField(model_name="zatcaorchestrationrun", old_name="processor_artifact_path", new_name="compliance_artifact_path"),
        migrations.RenameField(model_name="zatcaorchestrationrun", old_name="processor_artifact_hash", new_name="compliance_artifact_hash"),
        migrations.RenameField(model_name="zatcaorchestrationrun", old_name="processor_result", new_name="compliance_result"),
        migrations.AlterField(model_name="zatcasubmissionattempt", name="transport_executor", field=models.CharField(db_index=True, default="rust", max_length=16)),
    ]
