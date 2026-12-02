from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sitecontrol", "0028_alter_platformauditlog_action"),
    ]

    operations = [
        migrations.AddField(
            model_name="denomination",
            name="remittance_block_upward_without_confirm",
            field=models.BooleanField(
                default=True,
                help_text=(
                    "When enabled, hierarchy settlement posting (district→conference and above) "
                    "is blocked until inbound remittances for that period are confirmed."
                ),
            ),
        ),
    ]