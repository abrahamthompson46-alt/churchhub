"""Supplementary home dashboard panels (inbox, ministry, settlement, activity)."""

from __future__ import annotations

from dateutil.relativedelta import relativedelta
from django.urls import reverse
from django.utils import timezone

from church_system.church_scope import get_active_church
from dashboard import metrics, selectors
from organization.models import Church
from permissions.checks import (
    can_manage_finances,
    can_manage_members,
    can_manage_receipts,
    can_manage_member_records,
    can_manage_baptisms,
    can_run_cutoff,
    can_view_dashboard_finance,
    can_view_members,
    can_view_meetings,
    can_view_remittance,
    can_view_transactions,
)
from sitecontrol.services import church_has_feature


def get_notification_inbox(user, *, limit=5):
    notes = selectors.recent_notifications_for_user(user, limit=limit, unread_only=True)
    unread = selectors.unread_notification_count(user)
    items = []
    for note in notes:
        items.append({
            "pk": note.pk,
            "title": note.title,
            "message": note.message,
            "category": note.category,
            "severity": getattr(note, "severity", "INFO"),
            "occurrence_count": getattr(note, "occurrence_count", 1),
            "read": note.read,
            "created_at": note.created_at,
            "action_url": note.action_url or "",
        })
    return {"items": items, "unread_count": unread}


def get_attendance_panel(request):
    user = request.user
    church = get_active_church(request)
    if not church or not (can_view_members(user) or can_manage_members(user)):
        return None
    snap = selectors.worship_attendance_snapshot_for_church(church)
    if not snap:
        return {
            "empty": True,
            "hint": "Record Sabbath worship attendance to track presence trends.",
            "url_name": "meetings:attendance_create",
        }
    return {"empty": False, **snap}


def get_visitor_funnel_panel(request):
    church = get_active_church(request)
    user = request.user
    if not church or not (can_view_members(user) or can_manage_members(user)):
        return None
    counts = selectors.visitor_funnel_counts_for_church(church)
    if not counts.get("open_total"):
        return None
    return counts


def get_settlement_strip(request, church_ids):
    if not church_ids:
        return None
    user = request.user
    if not (
        can_manage_finances(user)
        or can_run_cutoff(user)
        or can_manage_receipts(user)
        or can_view_dashboard_finance(user)
        or can_view_remittance(user)
    ):
        return None
    from organization.models import Church

    church = get_active_church(request)
    if not church and church_ids:
        church = Church.objects.filter(pk=church_ids[0]).first()
    now = timezone.now()
    prior_month = (now.replace(day=1) - relativedelta(months=1)).date().replace(day=1)
    counts = selectors.remittance_scope_strip_counts(church_ids, prior_month)
    if not any(
        counts.get(key)
        for key in ("overdue", "transferred", "pending_transfer", "settlement_drafts")
    ):
        return None
    counts["period_label"] = prior_month.strftime("%B %Y")
    counts["cutoff_url"] = f"{reverse('dashboard:cutoff')}?month={prior_month.isoformat()}"
    if church and church_has_feature(church, "remittance"):
        counts["settlements_url"] = reverse("remittance:settlements")
    else:
        counts["settlements_url"] = ""
    return counts


def settlement_alerts_from_strip(strip):
    """Dashboard banners for remittance posture — omitted when all counts are zero."""
    if not strip:
        return []
    period = strip.get("period_label") or "prior month"
    items = []
    overdue = strip.get("overdue") or 0
    pending = strip.get("pending_transfer") or 0
    transferred = strip.get("transferred") or 0
    drafts = strip.get("settlement_drafts") or 0
    cutoff_url = strip.get("cutoff_url") or reverse("dashboard:cutoff")
    if overdue:
        items.append({
            "level": "danger",
            "text": f"{overdue} remittance overdue ({period}).",
            "url": cutoff_url,
        })
    if pending:
        items.append({
            "level": "warning",
            "text": f"{pending} remittance pending transfer ({period}).",
            "url": cutoff_url,
        })
    if transferred:
        items.append({
            "level": "info",
            "text": f"{transferred} remittance transferred ({period}).",
            "url": cutoff_url,
        })
    if drafts:
        draft_alert = {
            "level": "warning",
            "text": f"{drafts} settlement draft(s) to review.",
        }
        if strip.get("settlements_url"):
            draft_alert["url"] = strip["settlements_url"]
        else:
            draft_alert["url_name"] = "dashboard:cutoff"
        items.append(draft_alert)
    return items


def get_ministry_fund_panel(request):
    """Designated offering / ministry pot balances (church scope)."""
    user = request.user
    church = get_active_church(request)
    if not church or not can_view_dashboard_finance(user):
        return None
    from transactions.ministry_funds import ministry_fund_balances

    rows = ministry_fund_balances(church)
    if not rows:
        return None
    return {
        "church_name": church.name,
        "as_of": timezone.localdate(),
        "rows": rows,
    }


def get_budget_glance(request):
    from budgets.services import (
        attach_forecast,
        budget_kpis,
        budget_summary,
        income_rolling_map_for_rows,
    )
    from budgets.workflow import control_plan_for_scope

    user = request.user
    church = get_active_church(request)
    if not church or not can_manage_finances(user):
        return None
    if not church_has_feature(church, "budgets"):
        return None
    year = timezone.localdate().year
    control = control_plan_for_scope(level="CHURCH", year=year, church=church)
    if not control:
        return {
            "year": year,
            "needs_adoption": True,
            "url_name": "budgets:list",
        }
    try:
        rows = budget_summary(church, year, level="CHURCH", plan=control)
    except Exception:
        return None
    if not rows:
        return None
    rolling = income_rolling_map_for_rows(rows, year, "CHURCH", church=church)
    rows = attach_forecast(rows, year, income_rolling_map=rolling)
    kpis = budget_kpis(rows)
    at_risk = sum(
        1
        for r in rows
        if r.get("tracks_actual")
        and r.get("projected_favorable") is False
    )
    from budgets.selectors import submitted_plans_count_for_user

    pending_approval = submitted_plans_count_for_user(user)
    return {
        "year": year,
        "expense_budgeted": kpis["expense_budgeted"],
        "expense_actual": kpis["expense_actual"],
        "over_budget_count": kpis["over_budget_count"],
        "income_below_count": kpis.get("income_below_count", 0),
        "expense_over_count": kpis.get("expense_over_count", 0),
        "at_risk_count": at_risk,
        "pending_approval_count": pending_approval,
        "url_name": "budgets:list",
    }


def get_recent_activity_panel(request, church_ids, *, limit=8):
    user = request.user
    if not church_ids:
        return None
    if not (
        can_manage_finances(user)
        or can_manage_receipts(user)
        or can_view_transactions(user)
    ):
        return None
    return selectors.recent_financial_activity(church_ids, limit=limit)


def get_member_role_extras(request):
    """Richer staff/member home: next service meeting + church contact."""
    user = request.user
    church = get_active_church(request) or user.church
    if not church:
        return {}
    extras = {
        "church_name": church.name,
        "church_phone": getattr(church, "phone", "") or "",
        "church_email": getattr(church, "email", "") or "",
    }
    if can_view_meetings(user):
        from meetings.models import Meeting, MeetingStatus

        now = timezone.now()
        nxt = (
            Meeting.objects.filter(
                church=church,
                scheduled_at__gte=now,
                status=MeetingStatus.SCHEDULED,
            )
            .order_by("scheduled_at")
            .first()
        )
        if nxt:
            extras["next_meeting"] = {
                "title": nxt.title,
                "when": nxt.scheduled_at,
                "url_name": "meetings:detail",
                "url_kwargs": {"pk": nxt.pk},
            }
    extras["portal_url"] = reverse("portal:home")
    extras["calendar_url"] = reverse("announcements:upcoming_calendar")
    return extras


_CHART_CHURCH_LIMIT = 40
_CHART_SHORT_LABEL = 12


def _membership_chart_short_label(name, code=""):
    """Axis label: keep a short church name so bars stay readable."""
    name = (name or "").strip()
    if not name:
        return (code or "—")[:_CHART_SHORT_LABEL]
    if len(name) <= _CHART_SHORT_LABEL:
        return name
    words = name.split()
    if len(words) >= 2 and len(words[0]) <= 10:
        initials = "".join(w[0] for w in words[1:3] if w and not w.isdigit())
        tail = words[-1] if words[-1].isdigit() else ""
        candidate = f"{words[0]} {initials} {tail}".strip()
        if len(candidate) <= _CHART_SHORT_LABEL + 4:
            return candidate
    return name[: _CHART_SHORT_LABEL - 1] + "…"


def get_membership_analysis(
    church_ids,
    month_start,
    *,
    view=None,
    district_id=None,
    conference_id=None,
):
    """Active-member comparison by church, district, and conference (caller-scoped ids)."""
    import json

    if not church_ids:
        return None
    filter_district_id = str(district_id or "")
    filter_conference_id = str(conference_id or "")
    churches = list(
        Church.objects.filter(pk__in=church_ids)
        .select_related("district__zone__conference")
        .order_by("district__name", "name")
    )
    if not churches:
        return None
    growth = selectors.membership_growth_by_church(list(church_ids), month_start)
    active_map = selectors.active_status_counts_by_church(list(church_ids))
    church_rows = []
    district_map = {}
    conference_map = {}
    church_points = []
    for church in churches:
        stats = growth.get(church.pk, {"current": 0, "new_mtd": 0})
        new_mtd = int(stats.get("new_mtd") or 0)
        current = int(active_map.get(church.pk) or 0)
        prior = max(current - new_mtd, 0)
        district = church.district
        conference = getattr(getattr(district, "zone", None), "conference", None) if district else None
        district_key = church.district_id or "none"
        district_id_str = str(church.district_id) if church.district_id else ""
        conference_id_str = str(conference.pk) if conference else ""
        row = {
            "church_id": church.pk,
            "church": church.name,
            "district": district.name if district else "—",
            "district_id": church.district_id,
            "conference": conference.name if conference else "—",
            "conference_id": conference.pk if conference else None,
            "members": current,
            "new_mtd": new_mtd,
            "delta_pct": metrics.pct_change(current, prior),
            "focus_url": f"{reverse('dashboard:home')}?church={church.id}",
        }
        church_rows.append(row)
        church_points.append(
            {
                "label": church.name,
                "short": _membership_chart_short_label(church.name, church.code),
                "full": church.name,
                "value": current,
                "url": row["focus_url"],
                "district_id": district_id_str,
                "district_key": district_key,
                "district": row["district"],
                "conference_id": conference_id_str,
                "conference": row["conference"],
                "sub": row["district"],
            }
        )
        bucket = district_map.setdefault(
            district_key,
            {
                "district": row["district"],
                "district_id": district_id_str,
                "conference_id": conference_id_str,
                "members": 0,
                "new_mtd": 0,
                "church_count": 0,
            },
        )
        bucket["members"] += current
        bucket["new_mtd"] += new_mtd
        bucket["church_count"] += 1
        conf_bucket = conference_map.setdefault(
            conference.pk if conference else "none",
            {
                "conference": row["conference"],
                "conference_id": conference_id_str,
                "members": 0,
                "new_mtd": 0,
                "church_count": 0,
                "district_count": set(),
            },
        )
        conf_bucket["members"] += current
        conf_bucket["new_mtd"] += new_mtd
        conf_bucket["church_count"] += 1
        if church.district_id:
            conf_bucket["district_count"].add(church.district_id)

    district_rows = []
    for bucket in district_map.values():
        prior = max(bucket["members"] - bucket["new_mtd"], 0)
        bucket["delta_pct"] = metrics.pct_change(bucket["members"], prior)
        district_rows.append(bucket)
    district_rows.sort(key=lambda r: (-r["members"], r["district"]))

    conference_rows = []
    for bucket in conference_map.values():
        prior = max(bucket["members"] - bucket["new_mtd"], 0)
        bucket["delta_pct"] = metrics.pct_change(bucket["members"], prior)
        bucket["district_count"] = len(bucket["district_count"])
        conference_rows.append(bucket)
    conference_rows.sort(key=lambda r: (-r["members"], r["conference"]))

    for point in church_points:
        tot = district_map.get(point.get("district_key") or "none", {}).get("members") or 0
        point["share_pct"] = int(round(100 * point["value"] / tot)) if tot else 0
        point.pop("district_key", None)

    church_points.sort(key=lambda r: (-r["value"], r["label"]))
    truncated = 0
    chart_points = church_points
    if len(church_points) > _CHART_CHURCH_LIMIT:
        head = church_points[: _CHART_CHURCH_LIMIT - 1]
        rest = church_points[_CHART_CHURCH_LIMIT - 1 :]
        truncated = len(rest)
        other_label = f"Other ({truncated} churches)"
        chart_points = head + [
            {
                "label": other_label,
                "short": "Other",
                "full": other_label,
                "value": sum(p["value"] for p in rest),
                "url": "",
                "district_id": "",
                "district": "",
                "conference_id": "",
                "conference": "",
                "sub": "",
                "share_pct": None,
            }
        ]

    total_members = sum(r["members"] for r in church_rows)
    total_new = sum(r["new_mtd"] for r in church_rows)
    levels = ["church"]
    if len(church_rows) > 1:
        levels.append("district")
    if len(conference_rows) > 1:
        levels.append("conference")

    default_level = "church"
    if "district" in levels and len(church_rows) >= 6 and len(district_rows) > 1:
        default_level = "district"
    if view in levels:
        default_level = view

    chart = {
        "total": total_members,
        "levels": levels,
        "default_level": default_level,
        "selected_district": filter_district_id,
        "selected_conference": filter_conference_id,
        "truncated": truncated,
        "churches": chart_points,
        "districts": [
            {
                "label": r["district"],
                "short": _membership_chart_short_label(r["district"]),
                "full": r["district"],
                "value": r["members"],
                "sub": f"{r['church_count']} church{'es' if r['church_count'] != 1 else ''}",
                "district_id": r["district_id"],
                "conference_id": r["conference_id"],
            }
            for r in district_rows
        ],
        "conferences": [
            {
                "label": r["conference"],
                "short": _membership_chart_short_label(r["conference"]),
                "full": r["conference"],
                "value": r["members"],
                "sub": f"{r['church_count']} churches · {r['district_count']} districts",
                "conference_id": r["conference_id"],
            }
            for r in conference_rows
        ],
        "district_filters": [
            {"id": r["district_id"], "label": r["district"]}
            for r in district_rows
            if r["district_id"]
        ],
        "conference_filters": [
            {"id": r["conference_id"], "label": r["conference"]}
            for r in conference_rows
            if r["conference_id"]
        ],
    }
    return {
        "churches": church_rows,
        "districts": district_rows,
        "conferences": conference_rows,
        "show_districts": len(district_rows) > 1 or (len(church_rows) > 1 and district_rows),
        "show_conferences": len(conference_rows) > 1,
        "totals": {
            "members": total_members,
            "new_mtd": total_new,
            "delta_pct": metrics.pct_change(total_members, max(total_members - total_new, 0)),
            "church_count": len(church_rows),
        },
        "period_label": month_start.strftime("%B %Y"),
        "chart": chart,
        "chart_json": json.dumps(chart),
    }


def get_dashboard_coaching_hints(context):
    """Actionable empty-state hints when panels are clear."""
    hints = []
    role = context.get("dashboard_role")
    scope = context.get("dashboard_scope")
    queue = context.get("action_queue") or []
    if not queue:
        if role == "treasury":
            if context.get("church_focused"):
                hints.append({
                    "text": "Open the business day, then record a receipt.",
                    "url_name": "transactions:record_receipt",
                })
            else:
                hints.append({
                    "text": "Select a congregation to open the teller and record receipts.",
                    "url_name": "dashboard:home",
                })
        elif role in ("leadership", "secretary"):
            hints.append({
                "text": "Review visitor follow-ups and record Sabbath attendance.",
                "url_name": "members:visitor_list",
            })
        elif role == "member":
            hints.append({
                "text": "Check upcoming events on the church calendar.",
                "url_name": "announcements:upcoming_calendar",
            })
    if scope and not scope.finance_church_ids and context.get("show_finance"):
        hints.append({
            "text": "Select a church in the toolbar to see financial charts.",
            "url_name": "dashboard:home",
        })
    return hints[:3]


def get_do_next_steps(request, dashboard_role, action_queue, *, include_idle=True):
    """Inbox suggestions: pending queue first, then idle duties when the queue is empty."""
    steps = []
    seen = set()
    for item in action_queue or []:
        key = item.get("kind") or item.get("title")
        if not key or key in seen:
            continue
        seen.add(key)
        steps.append({
            "label": item.get("title") or "",
            "detail": item.get("subtitle") or "",
            "count": item.get("count") or 0,
            "url_name": item.get("url_name") or "",
            "url_suffix": item.get("url_suffix") or "",
            "priority": item.get("priority") or "medium",
        })
        if len(steps) >= 4:
            return steps

    if not include_idle or steps:
        return steps

    user = request.user
    church = get_active_church(request)

    def _idle(label, detail, url_name, url_suffix=""):
        if url_name in seen:
            return
        seen.add(url_name)
        steps.append({
            "label": label,
            "detail": detail,
            "count": 0,
            "url_name": url_name,
            "url_suffix": url_suffix,
            "priority": "low",
        })

    if dashboard_role in ("treasury", "finance", "district_treasury"):
        if church and can_manage_receipts(user):
            _idle("Record a receipt", "Tithe and combined offerings start remittance payable.", "transactions:record_receipt")
        if (
            can_manage_finances(user)
            or can_run_cutoff(user)
            or can_view_dashboard_finance(user)
        ):
            _idle("Remittance desk", "Confirm due amounts, settle if needed, then pay district.", "dashboard:cutoff")
    elif dashboard_role in ("secretary",):
        if can_view_members(user) or can_manage_members(user):
            _idle("Visitors", "Record visits, then convert when they join.", "members:visitor_list")
        if can_manage_member_records(user) or can_manage_baptisms(user):
            _idle("Baptism register", "Add a baptism from the register for the member.", "members:baptism_register")
        if can_view_meetings(user):
            _idle("Attendance", "Mark Sabbath worship attendance.", "meetings:attendance_list")
    elif dashboard_role in ("leadership", "admin", "overseer", "district_overseer"):
        from church_system.navigation import _can_access_work_inbox

        if _can_access_work_inbox(user):
            _idle(
                "Work inbox",
                "Journals, minutes, announcements, and welfare in one list.",
                "dashboard:work_inbox",
            )
        if can_view_members(user):
            _idle("Member directory", "Review membership for your church.", "members:list")

    return steps[:4]


def get_portal_staff_alerts(request):
    from permissions.checks import can_view_portal_submissions
    from portal.models import SpiritualSubmissionKind
    from portal.spiritual_services import count_new_praise_submissions, count_new_submissions

    if not can_view_portal_submissions(request.user):
        return None
    prayer_new = count_new_submissions(
        request.user, request, kind=SpiritualSubmissionKind.PRAYER
    )
    praise_new = count_new_praise_submissions(request.user, request)
    if not prayer_new and not praise_new:
        return None
    return {
        "prayer_new": prayer_new,
        "praise_new": praise_new,
        "prayer_url": reverse("portal:staff_submissions") + "?kind=PRAYER",
        "praise_url": reverse("portal:staff_submissions") + "?kind=THANKSGIVING",
        "announcement_url": reverse("announcements:announcement_list"),
    }


def get_member_portal_banner(user):
    from permissions.checks import can_create_announcements
    from portal.views import user_can_use_member_portal

    if not user_can_use_member_portal(user):
        return None
    announcement_url = (
        reverse("announcements:create_announcement")
        if can_create_announcements(user)
        else reverse("announcements:announcement_list")
    )
    return {
        "portal_home_url": reverse("portal:home"),
        "prayer_url": reverse("portal:prayer_request"),
        "thanksgiving_url": reverse("portal:thanksgiving_testimony"),
        "announcement_url": announcement_url,
    }
