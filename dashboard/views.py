from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.models import UserRole
from announcements.services import pending_for_user
from church_system.church_scope import get_active_church
from church_system.flash import flash_exception, flash_success, flash_warning
from dashboard import repositories as repo
from dashboard import selectors
from dashboard.services import (
    _church_finance_as_of,
    build_home_context,
    get_action_queue,
    get_quick_actions,
    get_remittance_desk,
    parse_remittance_view_month,
)
from dashboard.utils import safe_internal_redirect
from permissions.checks import (
    can_manage_finances,
    can_run_cutoff,
    can_view_dashboard_finance,
)
from transactions.services import generate_monthly_cutoff


def _can_view_remittance_desk(user):
    return (
        can_manage_finances(user)
        or can_run_cutoff(user)
        or can_view_dashboard_finance(user)
    )


def _can_save_cutoff_snapshot(user):
    return can_manage_finances(user) or can_run_cutoff(user)


def _apply_church_switch(request, church_param):
    """
    Set or clear session church from a form value.

    Empty string or 'all' clears current_church_id. A valid UUID among
    manageable churches sets it. GET query strings are not used.
    """
    if church_param is None:
        return
    value = str(church_param).strip()
    if value == "" or value.lower() == "all":
        request.session.pop("current_church_id", None)
        return
    church = selectors.manageable_church_by_pk(request.user, value)
    if church:
        request.session["current_church_id"] = str(church.id)


@login_required
def teller_console_api(request):
    """JSON feed for live teller daily summary (auto-refresh on dashboard)."""
    from permissions.checks import can_manage_finances, can_view_transactions
    from transactions.treasury import get_cash_position, get_teller_daily_summary

    if not (can_manage_finances(request.user) or can_view_transactions(request.user)):
        return JsonResponse({"error": "forbidden"}, status=403)

    church = get_active_church(request)
    if not church:
        return JsonResponse({"error": "no_church", "tellers": [], "totals": {}})

    summary = get_teller_daily_summary(church)
    cash = get_cash_position(church)

    def _dec(value):
        return f"{value:.2f}"

    return JsonResponse({
        "business_date": summary["business_date"].isoformat() if summary["business_date"] else None,
        "working_day_open": summary["working_day_open"],
        "tellers": [
            {
                **{k: v for k, v in row.items() if k not in ("receipts", "expenses", "transfers")},
                "receipts": _dec(row["receipts"]),
                "expenses": _dec(row["expenses"]),
                "transfers": _dec(row["transfers"]),
            }
            for row in summary["tellers"]
        ],
        "totals": {
            "entries": summary["totals"].get("entries", 0),
            "receipts": _dec(summary["totals"].get("receipts", 0)),
            "expenses": _dec(summary["totals"].get("expenses", 0)),
            "transfers": _dec(summary["totals"].get("transfers", 0)),
            "pending": summary["totals"].get("pending", 0),
        },
        "cash_position": {
            "cash": _dec(cash["cash"]),
            "bank": _dec(cash["bank"]),
            "petty_cash": _dec(cash["petty_cash"]),
            "total_liquid": _dec(cash["total_liquid"]),
        },
    })


@login_required
def home(request):
    context = build_home_context(request)
    return render(request, "dashboard/home.html", context)


@login_required
def work_inbox(request):
    """Single list of pending journals, minutes, announcements, welfare, and gates."""
    user = request.user
    if getattr(user, "is_platform_user", False) or getattr(user, "role", None) == UserRole.MEMBER:
        return HttpResponseForbidden("Staff inbox only.")
    from dashboard.home_panels import get_do_next_steps
    from dashboard.services import get_dashboard_role

    queue = get_action_queue(request, user)
    role = get_dashboard_role(user)
    return render(request, "dashboard/inbox.html", {
        "action_queue": queue,
        "do_next_steps": get_do_next_steps(
            request, role, queue, include_idle=not queue
        ),
        "dashboard_role": role,
    })


@login_required
@require_POST
def pin_quick_action(request):
    """Pin or unpin a quick-action label in session (max 3)."""
    label = (request.POST.get("label") or "").strip()
    from dashboard.scope import resolve_dashboard_scope

    scope = resolve_dashboard_scope(request)
    church = scope.primary_church if scope.level == "CHURCH" else None
    actions = get_quick_actions(request.user, active_church=church)
    valid = {a.get("label") for a in actions if a.get("label")}
    pinned = list(request.session.get("dashboard_pinned_labels") or [])
    if label in valid:
        if label in pinned:
            pinned = [entry for entry in pinned if entry != label]
        else:
            pinned = [label] + [entry for entry in pinned if entry != label]
            pinned = pinned[:3]
        request.session["dashboard_pinned_labels"] = pinned
    return redirect("dashboard:home")


@login_required
@require_POST
def switch_church(request):
    _apply_church_switch(request, request.POST.get("church"))
    target = safe_internal_redirect(request.POST.get("next") or "", None)
    return redirect(target or "dashboard:home")


@login_required
def notification_list(request):
    unread_only = request.GET.get("unread") == "1"
    category = (request.GET.get("category") or "").strip().upper()
    severity = (request.GET.get("severity") or "").strip().upper()
    qs = selectors.notifications_for_user(
        request.user,
        unread_only=unread_only,
        category=category,
        severity=severity,
    )
    unread = selectors.unread_notification_count(request.user)
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))
    from dashboard.models import Notification

    return render(request, "dashboard/notifications.html", {
        "notifications": page_obj,
        "page_obj": page_obj,
        "unread_count": unread,
        "unread_only": unread_only,
        "category": category,
        "severity": severity,
        "categories": Notification.CATEGORY_CHOICES,
        "severities": Notification.SEVERITY_CHOICES,
    })


@login_required
def notification_open(request, pk):
    """Mark read and follow action URL (dashboard inbox / platform bell)."""
    notification = selectors.notification_for_user(request.user, pk)
    repo.mark_notification_read(notification)
    target = safe_internal_redirect(notification.action_url, None)
    if target:
        return redirect(target)
    return redirect("dashboard:notifications")


@login_required
@require_POST
def notification_mark_read(request, pk):
    notification = selectors.notification_for_user(request.user, pk)
    repo.mark_notification_read(notification)

    follow = request.POST.get("follow")
    if follow and notification.action_url:
        target = safe_internal_redirect(notification.action_url, None)
        if target:
            return redirect(target)

    next_url = request.POST.get("next") or ""
    safe_next = safe_internal_redirect(next_url, None)
    if safe_next:
        return redirect(safe_next)

    return redirect("dashboard:notifications")


@login_required
@require_POST
def notification_delete(request, pk):
    notification = selectors.notification_for_user(request.user, pk)
    repo.delete_notification(notification)
    flash_success(request, "Notification removed.")
    return redirect("dashboard:notifications")


@login_required
@require_POST
def notification_mark_all_read(request):
    repo.mark_all_notifications_read(request.user)
    flash_success(request, "All notifications marked as read.", title="Inbox updated")
    return redirect("dashboard:notifications")


@login_required
def notification_count(request):
    count = selectors.unread_notification_count(request.user)
    return JsonResponse({"count": count})


@login_required
@require_POST
def custom_logout(request):
    from church_system.denomination_scope import get_active_denomination

    denomination = get_active_denomination(request)
    denomination_id = str(denomination.pk) if denomination else None
    logout(request)
    if denomination_id:
        request.session["active_denomination_id"] = denomination_id
    return render(request, "logged_out.html")


@login_required
def cutoff(request):
    if not _can_view_remittance_desk(request.user):
        return HttpResponseForbidden("Finance permission required.")

    try:
        church = get_active_church(request)
        if not church:
            flash_warning(
                request,
                "Choose a church from the toolbar to view remittance payable.",
                title="Church required",
            )
            return render(request, "dashboard/cutoff.html", {
                "monthly_total": 0,
                "remaining": 0,
                "can_recompute": False,
                "can_remit": False,
            })

        as_of = _church_finance_as_of(church)
        view_month = parse_remittance_view_month(request.GET.get("month"))

        if request.method == "POST" and request.POST.get("recompute") == "1":
            if not _can_save_cutoff_snapshot(request.user):
                return HttpResponseForbidden("Cut-off snapshot permission required.")
            recompute_month = view_month or as_of
            generate_monthly_cutoff(church, recompute_month)
            flash_success(
                request,
                "Saved a cut-off snapshot from live remittance payable accounts for this working-day month.",
                title="Snapshot saved",
            )
            if view_month:
                return redirect(f"{reverse('dashboard:cutoff')}?month={view_month.isoformat()}")
            return redirect("dashboard:cutoff")

        desk = get_remittance_desk(church, request.user, view_month=view_month)
        month_close_focus = (request.GET.get("step") or "").strip()[:40]
        return render(request, "dashboard/cutoff.html", {
            "monthly_total": desk["live_total"],
            "remaining": desk["remaining"],
            "cutoff": desk["cutoff"],
            "cutoff_persisted": desk["cutoff_persisted"],
            "can_recompute": desk["can_recompute"],
            "can_remit": desk["can_remit"],
            "desk": desk,
            "idempotency_key": desk["idempotency_key"],
            "month_close_focus": month_close_focus,
        })
    except Exception as exc:
        flash_exception(request, exc, title="Remittance desk unavailable")
        return render(request, "dashboard/cutoff.html", {
            "monthly_total": 0,
            "remaining": 0,
            "can_recompute": False,
            "can_remit": False,
        })


@login_required
def pending_announcements_ajax(request):
    from accounts.permissions import can_approve_announcements

    count = pending_for_user(request.user).count() if can_approve_announcements(request.user) else 0
    return JsonResponse({"count": count})
