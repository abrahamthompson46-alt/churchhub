"""Read helpers for enterprise audit (authorization stays in views/services)."""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from audit.models import AuditEvent
from church_system.church_scope import filter_by_church
from permissions.scoping import get_manageable_churches


def scoped_events_qs(user, request=None):
    """Events for churches the user may manage. Empty if none."""
    churches = get_manageable_churches(user)
    qs = AuditEvent.objects.select_related("actor", "church", "denomination").filter(
        church__in=churches
    )
    if request is not None:
        qs = filter_by_church(qs, request)
    return qs


def event_for_user(user, pk):
    return scoped_events_qs(user).filter(pk=pk).first()


def summary_counts(user, *, days=7, request=None):
    since = timezone.now() - timedelta(days=days)
    qs = scoped_events_qs(user, request=request).filter(occurred_at__gte=since)
    by_action = list(qs.values("action").annotate(total=Count("id")).order_by("-total")[:12])
    return {
        "days": days,
        "total": qs.count(),
        "by_action": by_action,
        "church_count": get_manageable_churches(user).count(),
    }


def recent_audit_events(user, *, request=None, days=7, limit=20):
    """Most recent scoped events for summary drill-down (view_enterprise_audit only)."""
    since = timezone.now() - timedelta(days=days)
    return list(
        scoped_events_qs(user, request=request)
        .filter(occurred_at__gte=since)
        .order_by("-occurred_at")[:limit]
    )


def mask_audit_actor_label(actor, actor_role=""):
    """Privacy-safe actor label for summary-only enterprise controls (e.g. district admin)."""
    if not actor:
        return "System"
    full = (actor.get_full_name() or "").strip()
    if full:
        parts = full.split()
        if len(parts) >= 2:
            label = f"{parts[0][0]}. {parts[-1][0]}."
        else:
            label = f"{full[0]}."
    else:
        label = f"{(getattr(actor, 'username', None) or '?')[0]}."
    if actor_role:
        return f"{label} ({actor_role})"
    return label


def recent_audit_feed(user, *, request=None, days=7, limit=20, privacy=False):
    """Rows for controls home; privacy=True masks actors and omits detail drill-down."""
    events = recent_audit_events(user, request=request, days=days, limit=limit)
    rows = []
    for event in events:
        row = {
            "event": event,
            "privacy": privacy,
            "actor_label": mask_audit_actor_label(event.actor, event.actor_role),
        }
        rows.append(row)
    return rows
