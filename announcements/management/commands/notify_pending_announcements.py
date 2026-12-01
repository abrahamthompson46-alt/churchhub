"""Re-send inbox notifications for announcements still in the pending queue."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from announcements import selectors
from announcements.notifications import notify_announcement_pending, notify_announcement_submitted


class Command(BaseCommand):
    help = "Notify approvers and submitters for pending announcements (idempotent via event_key)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Count pending rows only; do not create notifications.",
        )

    def handle(self, *args, **options):
        dry_run = bool(options["dry_run"])
        pending = selectors.pending_announcements_base_qs().order_by("created_at")
        count = pending.count()
        if dry_run:
            self.stdout.write(self.style.SUCCESS(f"Would notify for {count} pending announcement(s)."))
            return
        approver_notes = 0
        submitter_notes = 0
        for ann in pending:
            recipients = notify_announcement_pending(ann)
            approver_notes += len(recipients)
            if notify_announcement_submitted(ann):
                submitter_notes += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Processed {count} pending announcement(s); "
                f"approver fan-out {approver_notes}, submitter notes {submitter_notes}."
            )
        )