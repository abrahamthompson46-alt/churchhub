"""In-app notifications for announcement pending / approve / reject."""

from __future__ import annotations

from django.urls import reverse

from dashboard.services import notify_user, notify_users


def notify_announcement_pending(announcement):
    from announcements.services import approvers_for_announcement

    if announcement is None or announcement.is_approved or announcement.is_rejected:
        return []
    recipients = approvers_for_announcement(announcement)
    if not recipients:
        return []
    url = reverse("announcements:pending_approvals")
    notify_users(
        recipients,
        f"Announcement awaiting approval — {announcement.title}",
        "A new announcement is waiting in the approval queue.",
        category="INFO",
        action_url=url,
        event_key=f"announcement.pending.{announcement.pk}",
    )
    return recipients


def notify_announcement_submitted(announcement):
    """Tell the submitter their item is queued (they are excluded from approver alerts)."""
    maker = getattr(announcement, "created_by", None)
    if not maker or not maker.is_active:
        return None
    if announcement.is_approved or announcement.is_rejected:
        return None
    return notify_user(
        maker,
        "Announcement submitted for approval",
        f'"{announcement.title}" is waiting for review.',
        category="INFO",
        action_url=reverse("announcements:my_announcements") + "?status=pending",
        event_key=f"announcement.submitted.{announcement.pk}",
    )


def notify_announcement_outcome(announcement, *, approved, actor=None, reason=""):
    maker = getattr(announcement, "created_by", None)
    if not maker or not maker.is_active:
        return None
    actor_id = getattr(actor, "pk", None)
    if actor_id and maker.pk == actor_id:
        return None
    verb = "approved" if approved else "rejected"
    url = reverse("announcements:announcement_detail", args=[announcement.pk]) if approved else ""
    message = f'Your announcement "{announcement.title}" was {verb}.'
    if reason and not approved:
        message = f"{message} Reason: {reason}"
    return notify_user(
        maker,
        f"Announcement {verb}",
        message,
        category="INFO",
        action_url=url,
        event_key=f"announcement.{verb}.{announcement.pk}",
    )