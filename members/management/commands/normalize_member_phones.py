"""Normalize stored member/visitor/family phone numbers to digits-only."""

from __future__ import annotations

from collections import defaultdict

from django.core.management.base import BaseCommand
from django.db import transaction

from church_system.phone import normalize_phone_storage
from members.models import Family, Member, Visitor


class Command(BaseCommand):
    help = "Strip phone formatting (e.g. (053) 790/1885 → 0537901885) on existing records."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report changes without writing to the database.",
        )

    def handle(self, *args, **options):
        dry_run = bool(options["dry_run"])
        updated = 0
        skipped_conflicts = []

        with transaction.atomic():
            updated += self._normalize_members(dry_run, skipped_conflicts)
            updated += self._normalize_visitors(dry_run)
            updated += self._normalize_families(dry_run)
            if dry_run:
                transaction.set_rollback(True)

        self.stdout.write(
            self.style.SUCCESS(f"{'Would update' if dry_run else 'Updated'} {updated} phone field(s).")
        )
        for line in skipped_conflicts[:20]:
            self.stdout.write(self.style.WARNING(line))
        if len(skipped_conflicts) > 20:
            self.stdout.write(f"… and {len(skipped_conflicts) - 20} more conflicts (resolve manually).")

    def _normalize_members(self, dry_run, skipped_conflicts):
        count = 0
        seen_by_church = defaultdict(set)
        for member in Member.objects.select_related("church").order_by("church_id", "created_at"):
            church_key = member.church_id
            new_phone = normalize_phone_storage(member.phone)
            new_emergency = normalize_phone_storage(member.emergency_contact_phone)
            if new_phone == (member.phone or "") and new_emergency == (member.emergency_contact_phone or ""):
                if new_phone:
                    seen_by_church[church_key].add(new_phone)
                continue
            if new_phone and new_phone in seen_by_church[church_key]:
                skipped_conflicts.append(
                    f"Skip member {member.pk} ({member.full_name}): "
                    f"normalized phone {new_phone} conflicts in church {member.church_id}."
                )
                continue
            if not dry_run:
                member.phone = new_phone
                member.emergency_contact_phone = new_emergency
                member.save(update_fields=["phone", "emergency_contact_phone"])
            if new_phone:
                seen_by_church[church_key].add(new_phone)
            count += 1
        return count

    def _normalize_visitors(self, dry_run):
        count = 0
        for visitor in Visitor.objects.filter(is_deleted=False):
            new_phone = normalize_phone_storage(visitor.phone)
            if new_phone == (visitor.phone or ""):
                continue
            if not dry_run:
                visitor.phone = new_phone
                visitor.save(update_fields=["phone"])
            count += 1
        return count

    def _normalize_families(self, dry_run):
        count = 0
        for family in Family.objects.filter(is_deleted=False):
            new_phone = normalize_phone_storage(family.phone)
            if new_phone == (family.phone or ""):
                continue
            if not dry_run:
                family.phone = new_phone
                family.save(update_fields=["phone"])
            count += 1
        return count