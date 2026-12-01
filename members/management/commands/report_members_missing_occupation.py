"""List members with no occupation on file (CSV to stdout)."""

from __future__ import annotations

import csv
import sys

from django.core.management.base import BaseCommand
from members.models import Member
from organization.models import Church


class Command(BaseCommand):
    help = "Report active members missing an occupation (optionally scoped to one church)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--church",
            default="",
            help="Church UUID — limit report to one local church.",
        )

    def handle(self, *args, **options):
        qs = Member.objects.filter(is_deleted=False, occupation__isnull=True).select_related(
            "church", "department"
        )
        church_id = (options.get("church") or "").strip()
        if church_id:
            if not Church.objects.filter(pk=church_id).exists():
                self.stderr.write(self.style.ERROR(f"Church not found: {church_id}"))
                return
            qs = qs.filter(church_id=church_id)

        writer = csv.writer(sys.stdout)
        writer.writerow(["member_id", "church", "name", "status", "phone", "department"])
        for member in qs.order_by("church__name", "last_name", "first_name"):
            writer.writerow(
                [
                    str(member.pk),
                    member.church.name if member.church_id else "",
                    member.full_name,
                    member.status,
                    member.phone or "",
                    member.department.name if member.department_id else "",
                ]
            )
        self.stderr.write(self.style.SUCCESS(f"Rows: {qs.count()}"))