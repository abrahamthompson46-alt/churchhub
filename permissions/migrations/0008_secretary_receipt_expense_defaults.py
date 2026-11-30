"""Align secretary matrix with treasury-only receipt/expense posting defaults."""

from django.db import migrations


def revoke_secretary_receipt_expense(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    RolePermission = apps.get_model("permissions", "RolePermission")
    for codename in ("manage_receipts", "manage_expenses"):
        perm = Permission.objects.filter(codename=codename).first()
        if not perm:
            continue
        RolePermission.objects.filter(role="SECRETARY", permission=perm).update(granted=False)


class Migration(migrations.Migration):

    dependencies = [
        ("permissions", "0007_risk_intelligence_perms"),
    ]

    operations = [
        migrations.RunPython(revoke_secretary_receipt_expense, migrations.RunPython.noop),
    ]