"""HTTP for enterprise controls (summary) and audit search (detail)."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render

from audit import selectors
from permissions.checks import (
    can_export_enterprise_audit,
    can_view_enterprise_audit,
    can_view_enterprise_controls,
    can_view_remittance,
    can_view_risk_alerts,
    permission_required,
)
from reports.exporters import export_table_csv


@login_required
@permission_required("view_enterprise_controls")
def controls_home(request):
    """Counts/tiles for all control users; District Admin has no event drill-down."""
    summary = selectors.summary_counts(request.user, days=7, request=request)
    can_detail = can_view_enterprise_audit(request.user)
    recent_feed = []
    if can_detail:
        recent_feed = selectors.recent_audit_feed(
            request.user,
            request=request,
            days=summary["days"],
            limit=20,
            privacy=False,
        )
    elif can_view_enterprise_controls(request.user):
        recent_feed = selectors.recent_audit_feed(
            request.user,
            request=request,
            days=summary["days"],
            limit=15,
            privacy=True,
        )
    from permissions.checks import can_view_remittance

    remittance_posture = None
    if can_view_remittance(request.user):
        from remittance.controls_posture import build_remittance_controls_posture

        remittance_posture = build_remittance_controls_posture(
            request.user, request=request, days=summary["days"]
        )

    return render(
        request,
        "audit/controls_home.html",
        {
            "summary": summary,
            "recent_feed": recent_feed,
            "can_detail": can_detail,
            "can_export": can_export_enterprise_audit(request.user),
            "can_risk": can_view_risk_alerts(request.user),
            "remittance_posture": remittance_posture,
        },
    )


@login_required
@permission_required("view_enterprise_controls")
def remittance_posture_export(request):
    """Scoped CSV of disputed inbound receipts and confirm-gate override audits."""
    if not can_view_remittance(request.user):
        raise PermissionDenied
    from remittance.controls_posture import remittance_controls_export_rows

    try:
        days = int(request.GET.get("days", 30))
    except (TypeError, ValueError):
        days = 30
    days = max(1, min(days, 366))
    headers, rows = remittance_controls_export_rows(request.user, days=days)
    from audit.services import emit_event

    emit_event(
        domain="REMITTANCE",
        action="export_controls_posture",
        actor=request.user,
        object_type="remittance_controls_csv",
        object_label=f"remittance controls ({days}d)",
        after={"row_count": len(rows), "days": days},
    )
    filename = f"remittance-controls-{days}d.csv"
    response = export_table_csv(headers, rows, filename=filename)
    return response


@login_required
@permission_required("view_enterprise_audit")
def audit_event_list(request):
    qs = selectors.scoped_events_qs(request.user, request=request)
    domain = (request.GET.get("domain") or "").strip()
    action = (request.GET.get("action") or "").strip()
    if domain:
        qs = qs.filter(domain=domain)
    if action:
        qs = qs.filter(action=action)
    if request.GET.get("export") == "csv":
        if not can_export_enterprise_audit(request.user):
            raise PermissionDenied
        headers = ["occurred_at", "domain", "action", "church", "actor", "object", "outcome"]
        rows = [
            [
                event.occurred_at.isoformat(timespec="seconds"),
                event.domain,
                event.action,
                event.church.name if event.church_id else "",
                str(event.actor or ""),
                event.object_label,
                event.outcome,
            ]
            for event in qs[:5000]
        ]
        return export_table_csv(headers, rows, "enterprise-audit.csv")
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(
        request,
        "audit/event_list.html",
        {
            "page_obj": page,
            "events": page,
            "filter_domain": domain,
            "filter_action": action,
            "can_export": can_export_enterprise_audit(request.user),
        },
    )


@login_required
@permission_required("view_enterprise_audit")
def audit_event_detail(request, pk):
    event = selectors.event_for_user(request.user, pk)
    if event is None:
        raise Http404()
    return render(request, "audit/event_detail.html", {"event": event})
