from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0011_federationconsent")]

    operations = [
        migrations.AddField(
            model_name="user",
            name="password_change_required",
            field=models.BooleanField(default=False),
        ),
    ]
