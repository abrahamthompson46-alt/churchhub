"""Dashboard widget registry — KPIs follow role, permission, and church vs subtree scope."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal, InvalidOperation

from permissions.roles import UserRole
from permissions.checks import (
    can_approve_transactions,
    can_manage_care_groups,
    can_manage_finances,
    can_manage_members,
    can_manage_receipts,
    can_post_settlements,
    can_run_cutoff,
    can_view_dashboard_finance,
    can_view_members,
    can_view_pending_approvals,
)

LAYOUT_PROFILES = {
    "admin": "executive",
    "overseer": "executive",
    "district_overseer": "district",
    "district_treasury": "district_treasury",
    "treasury": "treasury",
    "finance": "treasury",
    "secretary": "secretary",
    "leadership": "pastoral",
    "members": "pastoral",
    "member": "member",
}

WIDGET_ORDER = {
    "executive": (
        "churches",
        "action_items",
        "pending_approvals",
        "inbound_confirm",
        "active_members",
        "care_groups",
        "mtd_net",
        "expense_mtd",
        "mtd_combined",
        "mtd_tithe",
        "remittance_payable",
    ),
    "district": (
        "churches",
        "action_items",
        "active_members",
        "care_groups",
        "mtd_net",
        "expense_mtd",
        "mtd_combined",
        "remittance_payable",
        "pending_transfers",
    ),
    "district_treasury": (
        "churches",
        "action_items",
        "inbound_confirm",
        "pending_approvals",
        "mtd_net",
        "expense_mtd",
        "mtd_tithe",
        "mtd_combined",
        "remittance_payable",
    ),
    "pastoral": (
        "pending_approvals",
        "pending_transfers",
        "active_members",
        "care_groups",
        "income_mtd",
        "mtd_net",
        "expense_mtd",
        "mtd_tithe",
        "mtd_combined",
        "remittance_payable",
    ),
    "treasury": (
        "pending_approvals",
        "income_mtd",
        "mtd_net",
        "expense_mtd",
        "mtd_combined",
        "mtd_tithe",
        "remittance_payable",
    ),
    "secretary": (
        "active_members",
        "care_groups",
        "pending_transfers",
        "pending_approvals",
    ),
    "member": ("announcements", "upcoming"),
}


def layout_profile_for_role(dashboard_role: str) -> str:
    return LAYOUT_PROFILES.get(dashboard_role, "pastoral")


def user_can_use_finance_kpis(user) -> bool:
    """Money cards for operational finance roles — not clerks or members."""
    role = getattr(user, "role", "")
    if role in {UserRole.SECRETARY, UserRole.MEMBER}:
        return False
    if role in {UserRole.DISTRICT_PASTOR, UserRole.DISTRICT_TREASURY}:
        return can_view_dashboard_finance(user)
    return (
        can_manage_finances(user)
        or can_approve_transactions(user)
        or can_manage_receipts(user)
        or can_run_cutoff(user)
    )


def _money_widget(
    widget_id,
    label,
    value,
    hint,
    url_name,
    card_class="",
    report_key="",
    url_query="",
    delta_pct=None,
    compare_label="",
    empty_cta="",
):
    return {
        "id": widget_id,
        "type": "kpi",
        "label": label,
        "value": value,
        "value_is_money": True,
        "hint": hint,
        "empty_cta": empty_cta,
        "url_name": url_name,
        "report_key": report_key,
        "url_query": url_query,
        "card_class": card_class,
        "delta_pct": delta_pct,
        "compare_label": compare_label,
    }


def _count_widget(
    widget_id,
    label,
    value,
    hint,
    url_name,
    card_class="",
    report_key="",
    url_query="",
    url="",
):
    return {
        "id": widget_id,
        "type": "kpi",
        "label": label,
        "value": value,
        "value_is_money": False,
        "hint": hint,
        "url_name": url_name,
        "url": url,
        "report_key": report_key,
        "url_query": url_query,
        "card_class": card_class,
        "empty_cta": "",
    }


def _mtd_period_query(finance_bundle) -> str:
    """Business-month bounds + approved-only, matching dashboard KPI period."""
    start = finance_bundle.get("month_start_date") if finance_bundle else None
    if not isinstance(start, date):
        return "?status=APPROVED"
    last = monthrange(start.year, start.month)[1]
    end = date(start.year, start.month, last)
    return (
        f"?date_from={start.isoformat()}&date_to={end.isoformat()}&status=APPROVED"
    )


def _mtd_drill_query(finance_bundle, mtd_key: str) -> str:
    """Transaction list drill-down for a dashboard MTD KPI (`mtd=tithe`, etc.)."""
    base = _mtd_period_query(finance_bundle)
    if not mtd_key:
        return base
    return f"{base}&mtd={mtd_key}"


def _zero_receipt_cta(value) -> str:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return ""
    if amount == 0:
        return "Open the business day, then record a receipt."
    return ""


def build_kpi_widgets(
    *,
    user,
    dashboard_role,
    scope,
    finance_bundle,
    pending_transfers=0,
    member_home_kpis=None,
    is_control_center=False,
    remittance_enabled=True,
    care_group_count=0,
):
    """Permission- and scope-filtered KPI cards with operational destinations."""
    widgets = {}
    hint_scope = scope.finance_scope_label
    period = finance_bundle.get("period_label", "MTD") if finance_bundle else "MTD"
    subtree = scope.level == "SUBTREE"

    can_money = user_can_use_finance_kpis(user)
    show_members = can_view_members(user) or can_manage_members(user)

    if is_control_center and finance_bundle:
        widgets["churches"] = _count_widget(
            "churches",
            "Churches",
            finance_bundle["church_count"],
            f"{finance_bundle.get('district_count', 0)} districts · {hint_scope}",
            "organization:hierarchy",
        )
        widgets["action_items"] = _count_widget(
            "action_items",
            "Action items",
            finance_bundle["action_items"],
            f"{finance_bundle['pending_transactions']} pending · {finance_bundle['overdue_remittances']} overdue",
            "transactions:pending_approvals",
            card_class="cc-kpi-card--danger" if finance_bundle["action_items"] else "",
        )

    if show_members and finance_bundle is not None:
        member_hint = f"Across {hint_scope}" if subtree else "This church"
        widgets["active_members"] = _count_widget(
            "active_members",
            "Active members",
            finance_bundle.get("member_count", 0),
            member_hint,
            "members:list",
            url_query="?status=Active",
        )
        if can_view_members(user) or can_manage_care_groups(user):
            group_hint = f"Across {hint_scope}" if subtree else "This church"
            widgets["care_groups"] = _count_widget(
                "care_groups",
                "Care groups",
                care_group_count,
                group_hint,
                "members:care_group_list",
            )

    if show_members and pending_transfers:
        widgets["pending_transfers"] = _count_widget(
            "pending_transfers",
            "Pending transfers",
            pending_transfers,
            "Needs attention",
            "members:transfer_list",
            card_class="cc-kpi-card--warning",
        )

    pending_txn = (finance_bundle or {}).get("pending_transactions") or 0
    if pending_txn and (
        can_approve_transactions(user) or can_view_pending_approvals(user)
    ):
        widgets["pending_approvals"] = _count_widget(
            "pending_approvals",
            "Pending approvals",
            pending_txn,
            hint_scope,
            "transactions:pending_approvals",
            card_class="cc-kpi-card--warning",
        )

    if can_post_settlements(user):
        from remittance.inbound_receipt import (
            inbound_confirm_settlements_url,
            pending_inbound_confirmations_count,
        )

        inbound_n = pending_inbound_confirmations_count(user)
        if inbound_n:
            confirm_url = inbound_confirm_settlements_url(user)
            widgets["inbound_confirm"] = _count_widget(
                "inbound_confirm",
                "Awaiting bank confirm",
                inbound_n,
                "District confirms church remittance received",
                "",
                card_class="cc-kpi-card--warning",
                url=confirm_url or "",
            )

    finance_ready = (
        can_money
        and finance_bundle
        and scope.finance_church_ids
        and "mtd_tithe" in finance_bundle
    )

    compare = finance_bundle.get("compare_label", "prior month") if finance_bundle else ""

    if finance_ready:

        def _delta(key):
            return finance_bundle.get(f"{key}_delta_pct")

        period_query = _mtd_period_query(finance_bundle)
        hover_hint = f"{hint_scope} · {period}" if hint_scope else period

        widgets["mtd_net"] = _money_widget(
            "mtd_net",
            "Net MTD",
            finance_bundle["mtd_net"],
            hover_hint,
            "transactions:transaction_list",
            card_class="cc-kpi-card--success",
            url_query=period_query,
            delta_pct=_delta("mtd_net"),
            compare_label=compare,
        )
        widgets["mtd_combined"] = _money_widget(
            "mtd_combined",
            "Combined MTD",
            finance_bundle["mtd_combined"],
            hover_hint,
            "transactions:transaction_list",
            card_class="cc-kpi-card--accent",
            url_query=_mtd_drill_query(finance_bundle, "combined"),
            delta_pct=_delta("mtd_combined"),
            compare_label=compare,
            empty_cta=_zero_receipt_cta(finance_bundle["mtd_combined"]),
        )
        widgets["mtd_tithe"] = _money_widget(
            "mtd_tithe",
            "Tithe MTD",
            finance_bundle["mtd_tithe"],
            hover_hint,
            "transactions:transaction_list",
            card_class="cc-kpi-card--primary",
            url_query=_mtd_drill_query(finance_bundle, "tithe"),
            delta_pct=_delta("mtd_tithe"),
            compare_label=compare,
            empty_cta=_zero_receipt_cta(finance_bundle["mtd_tithe"]),
        )

        if not subtree:
            widgets["income_mtd"] = _money_widget(
                "income_mtd",
                "Income MTD",
                finance_bundle["mtd_income"],
                hover_hint,
                "transactions:transaction_list",
                card_class="cc-kpi-card--success",
                url_query=_mtd_drill_query(finance_bundle, "income"),
                delta_pct=_delta("mtd_income"),
                compare_label=compare,
                empty_cta=_zero_receipt_cta(finance_bundle["mtd_income"]),
            )
        widgets["expense_mtd"] = _money_widget(
            "expense_mtd",
            "Expenses MTD",
            finance_bundle["mtd_expense"],
            hover_hint,
            "transactions:transaction_list",
            card_class="cc-kpi-card--danger",
            url_query=_mtd_drill_query(finance_bundle, "expense"),
            delta_pct=_delta("mtd_expense"),
            compare_label=compare,
        )

        if remittance_enabled:
            widgets["remittance_payable"] = _money_widget(
                "remittance_payable",
                "Remittance payable",
                finance_bundle["mtd_remittance_payable"],
                hover_hint,
                "dashboard:cutoff",
                card_class="cc-kpi-card--warning",
            )

    if member_home_kpis:
        widgets["announcements"] = _count_widget(
            "announcements",
            "Announcements",
            member_home_kpis.get("announcements", 0),
            "Recent",
            "announcements:announcement_list",
        )
        widgets["upcoming"] = _count_widget(
            "upcoming",
            "Upcoming",
            member_home_kpis.get("upcoming", 0),
            "Next 30 days",
            "announcements:upcoming_calendar",
            card_class="cc-kpi-card--accent",
        )

    order = WIDGET_ORDER.get(layout_profile_for_role(dashboard_role), WIDGET_ORDER["pastoral"])
    return [widgets[key] for key in order if key in widgets]
