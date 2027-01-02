"""Report data builders — hierarchy-aware, read-only queries."""

from calendar import monthrange
from datetime import date, datetime, timedelta
from itertools import groupby
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from church_system.church_scope import get_user_church
from members.models import MembershipStatus
from permissions.checks import (
    can_manage_finances,
    can_manage_members,
    can_view_all_churches,
    can_view_finance_reports,
    can_view_members,
    can_view_reports,
)
from permissions.scoping import get_manageable_churches
from permissions.superadmin import is_superadmin
from sitecontrol.services import church_has_feature

from . import repositories as repo
from . import selectors
from .registry import PERIOD_CHOICES, REPORT_CATALOG
from .statement_classification import (
    BALANCE_SHEET_GROUPS,
    ROLE_ASSET,
    ROLE_CONTRA_ASSET,
    ROLE_FUND,
    ROLE_LIABILITY,
    ROLE_OPERATING_EXPENSE,
    ROLE_OPERATING_INCOME,
    balance_sheet_amount,
    statement_role,
    types_for_roles,
)

ASSET_TYPES = types_for_roles(ROLE_ASSET, ROLE_CONTRA_ASSET)
LIABILITY_TYPES = types_for_roles(ROLE_LIABILITY)
# Restricted funds. Combined retention is a fund balance, not operating surplus.
FUND_TYPES = types_for_roles(ROLE_FUND)
OPERATING_INCOME_TYPES = types_for_roles(ROLE_OPERATING_INCOME)
EXPENSE_TYPES = types_for_roles(ROLE_OPERATING_EXPENSE)

# Soft cap for detail rows in register-style reports (exports include note when truncated).
REPORT_ROW_LIMIT = 500


def _feature_allowed(user, church, feature_key):
    """Fail closed when church context is missing (superadmin excepted)."""
    if is_superadmin(user):
        return True
    if not church:
        return False
    return church_has_feature(church, feature_key)


def user_may_access_report(user, report_key, active_church=None):
    """
    Whether the user may run a catalog report.

    Requires view_reports plus the report's domain permission (finance/members/overseer),
    and feature gates fail closed without church context.
    """
    meta = REPORT_CATALOG.get(report_key)
    if not meta:
        return False
    if not can_view_reports(user):
        return False

    perm = meta["permission"]
    if perm == "finance":
        if not (can_manage_finances(user) or can_view_finance_reports(user)):
            return False
    elif perm == "members":
        if not (can_view_members(user) or can_manage_members(user)):
            return False
    elif perm == "overseer":
        if not can_view_all_churches(user):
            return False
    else:
        return False

    church = active_church or get_user_church(user)
    if meta.get("requires_advanced"):
        if not _feature_allowed(user, church, "advanced_reports"):
            return False
    if meta.get("requires_feature"):
        if not _feature_allowed(user, church, meta["requires_feature"]):
            return False
    return True


def reports_for_user(user, active_church=None):
    """Return report catalog entries this user may run."""
    available = []
    for key, meta in REPORT_CATALOG.items():
        if user_may_access_report(user, key, active_church=active_church):
            available.append({"key": key, **meta})
    return available


def parse_report_date(value):
    """Parse ISO date strings from async job params; pass through date objects."""
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        return date.fromisoformat(value[:10])
    raise ValueError(f"Invalid date value: {value!r}")


def _resolve_preset_range(period, today, start_date, end_date):
    """Apply preset period defaults; honor explicit start/end when provided."""
    if period == "weekly":
        default_start = today - timedelta(days=today.weekday())
        default_end = today
    elif period == "monthly":
        default_start = today.replace(day=1)
        default_end = today
    elif period == "quarterly":
        quarter_start_month = ((today.month - 1) // 3) * 3 + 1
        default_start = today.replace(month=quarter_start_month, day=1)
        default_end = today
    elif period == "semi_annual":
        half = 1 if today.month <= 6 else 7
        default_start = today.replace(month=half, day=1)
        default_end = today
    elif period == "annual":
        default_start = today.replace(month=1, day=1)
        default_end = today
        start = start_date if start_date is not None else default_start
        end = end_date if end_date is not None else default_end
        if start_date is None and end_date is not None:
            start = end.replace(month=1, day=1)
        return start, end
    else:
        return None

    start = start_date if start_date is not None else default_start
    end = end_date if end_date is not None else default_end
    return start, end


def resolve_date_range(period, start_date=None, end_date=None):
    today = timezone.now().date()
    start_date = parse_report_date(start_date) if start_date else None
    end_date = parse_report_date(end_date) if end_date else None
    if period == "custom" and start_date and end_date:
        return start_date, end_date
    preset = _resolve_preset_range(period, today, start_date, end_date)
    if preset is not None:
        return preset
    if start_date and end_date:
        return start_date, end_date
    return today.replace(day=1), today


def _churches_in_scope(request, conference_id=None, zone_id=None, district_id=None, church_id=None):
    return selectors.churches_in_scope(
        request,
        conference_id=conference_id,
        zone_id=zone_id,
        district_id=district_id,
        church_id=church_id,
    )


def _transactions_in_scope(request, start, end, **hierarchy):
    return selectors.transactions_in_scope(request, start, end, **hierarchy)


def _members_in_scope(request, **hierarchy):
    return selectors.members_in_scope(request, **hierarchy)


def log_report_access(*, user, report_key, action, params=None, row_count=0, church=None, export_format=""):
    return repo.create_access_audit(
        user=user,
        report_key=report_key,
        action=action,
        params=params,
        row_count=row_count,
        church=church,
        export_format=export_format,
    )


def audit_export(
    *,
    user,
    report_key,
    export_format,
    row_count=0,
    church=None,
    params=None,
):
    """
    Write ReportAccessAuditLog for a domain/module file export.

    Call before returning CSV/Excel/PDF from views that use ``reports.exporters``
    (or equivalent) outside the reports catalog runner.
    """
    from .models import ReportAccessAuditLog

    log_report_access(
        user=user,
        report_key=report_key,
        action=ReportAccessAuditLog.ACTION_EXPORT,
        params=params,
        row_count=row_count,
        church=church,
        export_format=export_format or "",
    )


def build_report(report_key, request, period="monthly", start_date=None, end_date=None, **hierarchy):
    start, end = resolve_date_range(period, start_date, end_date)
    builders = {
        "financial_summary": _financial_summary,
        "general_ledger": _general_ledger,
        "member_summary": _member_summary,
        "tithe_report": _tithe_report,
        "transfer_report": _transfer_report,
        "attendance_summary": _attendance_summary,
        "hierarchy_rollup": _hierarchy_rollup,
        "payroll_summary": _payroll_summary,
        "trial_balance": _trial_balance,
        "balance_sheet": _balance_sheet,
        "income_statement": _income_statement,
        "cash_position": _cash_position,
        "end_of_year_detailed": _end_of_year_detailed,
        "asset_register": _asset_register_report,
        "depreciation_schedule": _depreciation_schedule_report,
        "asset_hierarchy_rollup": _asset_hierarchy_rollup_report,
        "welfare_register": _welfare_register_report,
        "settlement_register": _settlement_register_report,
        "campaign_register": _campaign_register_report,
        "budget_vs_actual": _budget_vs_actual_report,
    }
    builder = builders.get(report_key)
    if not builder:
        raise ValueError(f"Unknown report: {report_key}")
    extra = {}
    if report_key == "campaign_register":
        extra["campaign_kind"] = hierarchy.pop("campaign_kind", "DISTRICT_FUNERAL")
    if report_key == "trial_balance":
        extra["show_zeros"] = _flag_enabled(hierarchy.pop("show_zeros", False))
    if report_key == "end_of_year_detailed":
        from reports.eoy_sections import default_eoy_sections

        extra["eoy_sections"] = hierarchy.pop("eoy_sections", None) or default_eoy_sections()
    data = builder(request, start, end, **extra, **hierarchy)
    data["period_label"] = dict(PERIOD_CHOICES).get(period, period)
    data["start_date"] = start
    data["end_date"] = end
    from reports.presentation import (
        build_report_document_context,
        normalize_statement_kpis,
    )

    data["document"] = build_report_document_context(request, **hierarchy)
    if stmt := data.get("statement"):
        stmt["kpis"] = normalize_statement_kpis(stmt.get("kpis"))
        data["statement"] = stmt
    data["drill_query"] = _report_drill_query(start, end, **hierarchy)
    return data


def _report_drill_query(start, end, **hierarchy) -> str:
    from urllib.parse import urlencode

    params = {
        "start_date": start.isoformat() if start else "",
        "end_date": end.isoformat() if end else "",
        "period": "custom",
    }
    for key in ("conference_id", "zone_id", "district_id", "church_id"):
        if hierarchy.get(key):
            params[key] = str(hierarchy[key])
    return urlencode(params)


def _ledger_narration(txn):
    text = (txn.description or "").strip()
    if text:
        return text
    return txn.get_transaction_type_display()


def build_account_activity(request, account, start, end, **hierarchy):
    """Journal lines for a single GL account (report drill-down)."""
    txns = selectors.ledger_transactions_for_account(request, account, start, end, **hierarchy)
    headers = ["Date", "Reference", "Church", "Narration", "Debit", "Credit", "Balance Δ"]
    rows = []
    total = Decimal("0")
    for txn in txns:
        narration = _ledger_narration(txn)
        for line in txn.lines.filter(account=account).order_by("-amount", "pk"):
            amount = _quantize(line.amount)
            total += amount
            debit = amount if amount > 0 else Decimal("0")
            credit = abs(amount) if amount < 0 else Decimal("0")
            rows.append(
                [
                    txn.date,
                    txn.reference or "",
                    txn.church.name,
                    narration,
                    debit if debit else "",
                    credit if credit else "",
                    amount,
                ]
            )
    statement = _statement(
        kpis=[
            {"label": "Period activity (signed)", "value": total, "tone": "primary"},
            {"label": "Journal lines", "value": len(rows), "tone": "accent", "format": "integer"},
        ],
        sections=[],
        notes=[
            f"Account {account.name} ({account.get_account_type_display()}) · {account.church.name}",
            "Amounts use the ledger sign convention (debit positive).",
        ],
    )
    return {
        "title": f"Account activity — {account.name}",
        "headers": headers,
        "rows": rows,
        "statement": statement,
        "account": account,
        "summary": {"line_count": len(rows), "signed_total": total},
    }


def _general_ledger(request, start, end, **hierarchy):
    """Line-level books of record: every approved journal in the period, with narration."""
    txns = selectors.ledger_transactions_in_scope(request, start, end, **hierarchy)
    journal_count = txns.count()
    total_lines = selectors.transaction_lines_for_transactions(txns).count()

    headers = [
        "Date",
        "Reference",
        "Church",
        "Type",
        "Narration",
        "Member",
        "Account",
        "Debit",
        "Credit",
    ]
    rows = []
    journals = []
    shown_lines = 0
    truncated = False
    total_debit = Decimal("0")
    total_credit = Decimal("0")

    for txn in txns:
        lines = sorted(txn.lines.all(), key=lambda line: (line.amount < 0, str(line.pk)))
        if not lines:
            continue
        if shown_lines and shown_lines + len(lines) > REPORT_ROW_LIMIT:
            truncated = True
            break
        narration = _ledger_narration(txn)
        member_name = txn.member.full_name if txn.member_id else ""
        journal = {
            "date": txn.date,
            "reference": txn.reference or "",
            "church": txn.church.name,
            "type": txn.get_transaction_type_display(),
            "narration": narration,
            "member": member_name,
            "lines": [],
        }
        for line in lines:
            amount = _quantize(line.amount)
            debit = amount if amount > 0 else Decimal("0")
            credit = abs(amount) if amount < 0 else Decimal("0")
            total_debit += debit
            total_credit += credit
            journal["lines"].append(
                {
                    "account": line.account.name,
                    "debit": debit,
                    "credit": credit,
                }
            )
            rows.append(
                [
                    txn.date,
                    txn.reference or "",
                    txn.church.name,
                    txn.get_transaction_type_display(),
                    narration,
                    member_name,
                    line.account.name,
                    debit if debit else "",
                    credit if credit else "",
                ]
            )
            shown_lines += 1
        journals.append(journal)

    ledger_groups = []
    for journal_date, group in groupby(journals, key=lambda j: j["date"]):
        ledger_groups.append({"date": journal_date, "journals": list(group)})

    if truncated:
        rows.append(
            [
                "… truncated",
                "",
                "",
                "",
                f"Showing {shown_lines} of {total_lines} lines",
                "",
                "",
                "",
                "",
            ]
        )

    notes = [
        "Approved, non-voided journals only. Pending and voided entries are excluded.",
        "Narration is the journal description; if blank, the transaction type is shown.",
        "Amounts follow the books of record (positive line = debit, negative = credit).",
    ]
    if truncated:
        notes.append(f"Display is capped at {REPORT_ROW_LIMIT} lines. Export the same view or narrow the period for the rest.")

    return {
        "title": "Detailed Financial Report",
        "headers": headers,
        "rows": rows,
        "truncated": truncated,
        "summary": {
            "journal_count": journal_count,
            "line_count": total_lines,
            "shown_lines": shown_lines,
            "total_debit": _quantize(total_debit),
            "total_credit": _quantize(total_credit),
        },
        "ledger": {"journals": journals, "groups": ledger_groups},
        "statement": _statement(
            kpis=[
                {"label": "Journals", "value": journal_count, "tone": "primary", "format": "integer"},
                {"label": "Lines", "value": total_lines, "tone": "primary", "format": "integer"},
                {"label": "Debits", "value": _quantize(total_debit), "tone": "success"},
                {"label": "Credits", "value": _quantize(total_credit), "tone": "success"},
            ],
            sections=[],
            notes=notes,
            balanced=_quantize(total_debit) == _quantize(total_credit) if shown_lines else None,
        ),
    }


def _financial_summary(request, start, end, **hierarchy):
    txns = _transactions_in_scope(request, start, end, **hierarchy)
    lines = selectors.transaction_lines_for_transactions(txns)

    def _sum_type(acc_type):
        return abs(selectors.sum_line_amount_for_type(lines, acc_type) or Decimal("0"))

    summary = {
        "tithe": _sum_type("TITHE"),
        "combined": _sum_type("COMBINED"),
        "income": _sum_type("INCOME") + _sum_type("COMBINED_RETENTION"),
        "expense": _sum_type("EXPENSE"),
        "transaction_count": txns.count(),
    }
    # Operating net is generic Income plus Combined Retention (local combined share).
    # Tithe and combined remit payable stay off this total.
    operating_net = summary["income"] - summary["expense"]
    giving_total = summary["tithe"] + summary["combined"]
    headers = ["Category", "Amount"]
    rows = [
        ["Tithe", summary["tithe"]],
        ["Combined Offering", summary["combined"]],
        ["Giving subtotal (Tithe + Combined)", giving_total],
        ["Church Income (operating)", summary["income"]],
        ["Expenses (operating)", summary["expense"]],
        ["Operating net (Income − Expense)", operating_net],
    ]
    statement = _statement(
        kpis=[
            {"label": "Tithe", "value": summary["tithe"], "tone": "primary"},
            {"label": "Combined offering", "value": summary["combined"], "tone": "accent"},
            {"label": "Operating income", "value": summary["income"], "tone": "success"},
            {"label": "Operating expense", "value": summary["expense"], "tone": "danger"},
            {
                "label": "Operating net",
                "value": operating_net,
                "tone": "success" if operating_net >= 0 else "danger",
            },
        ],
        sections=[
            {
                "id": "fs-tithe",
                "title": "Tithe",
                "total": summary["tithe"],
                "lines": _account_activity_lines(lines, ["TITHE"]),
                "empty": "No tithe posted in this period.",
            },
            {
                "id": "fs-combined",
                "title": "Combined offering",
                "total": summary["combined"],
                "lines": _account_activity_lines(lines, ["COMBINED"]),
                "empty": "No combined offering posted in this period.",
            },
            {
                "id": "fs-income",
                "title": "Church income (operating)",
                "total": summary["income"],
                "lines": _account_activity_lines(lines, ["INCOME", "COMBINED_RETENTION"]),
                "empty": "No operating income posted in this period.",
            },
            {
                "id": "fs-expense",
                "title": "Expenses (operating)",
                "total": summary["expense"],
                "lines": _account_activity_lines(lines, ["EXPENSE"]),
                "empty": "No operating expenses posted in this period.",
            },
        ],
        notes=[
            "Giving subtotal (tithe + combined) is "
            f"{giving_total}. Operating income includes Combined Retention Income "
            "(the church share of combined offering). Tithe and combined remittance "
            "payable are not operating income.",
            f"{summary['transaction_count']} approved journal(s) in this period.",
        ],
    )
    return {
        "title": "Financial Summary",
        "summary": summary,
        "headers": headers,
        "rows": rows,
        "statement": statement,
        "chart": {
            "labels": ["Tithe", "Combined offering", "Operating income", "Operating expense"],
            "amounts": [
                summary["tithe"],
                summary["combined"],
                summary["income"],
                summary["expense"],
            ],
        },
    }


def _member_summary(request, start, end, **hierarchy):
    members = _members_in_scope(request, **hierarchy)
    by_gender = selectors.member_gender_counts(members)
    by_status = selectors.member_status_counts(members)
    by_dept = selectors.member_department_counts(members)
    headers = ["Metric", "Count"]
    rows = [
        ["Total Members", members.count()],
        ["Active", members.filter(is_active=True, membership_status=MembershipStatus.ACTIVE).count()],
        ["Inactive", members.filter(is_active=False).count()],
    ]
    for g in by_gender:
        rows.append([f"Gender: {g['gender']}", g["count"]])
    for s in by_status:
        rows.append([f"Status: {s['membership_status']}", s["count"]])
    for d in by_dept[:10]:
        rows.append([f"Dept: {d['department__name']}", d["count"]])
    return {
        "title": "Member Summary",
        "by_gender": list(by_gender),
        "by_status": list(by_status),
        "by_department": list(by_dept),
        "headers": headers,
        "rows": rows,
        "member_dashboard": _member_dashboard_for_report(request, members),
    }


def _member_dashboard_for_report(request, members_qs):
    from dashboard.member_summary import build_member_dashboard

    church_ids = list(members_qs.values_list("church_id", flat=True).distinct())
    return build_member_dashboard(request, church_ids=church_ids)


def _tithe_report(request, start, end, **hierarchy):
    txns = _transactions_in_scope(request, start, end, **hierarchy)
    aggregates = selectors.tithe_combined_by_member(txns)

    member_totals = {}
    for row in aggregates:
        key = row["transaction__member_id"]
        if key not in member_totals:
            member_totals[key] = {
                "name": f"{row['transaction__member__first_name']} {row['transaction__member__last_name']}".strip(),
                "last_name": row["transaction__member__last_name"] or "",
                "tithe": Decimal("0"),
                "combined": Decimal("0"),
            }
        amount = abs(row["total"] or Decimal("0"))
        if row["account__account_type"] == "TITHE":
            member_totals[key]["tithe"] += amount
        else:
            member_totals[key]["combined"] += amount

    headers = ["Member", "Tithe", "Combined", "Total"]
    rows = []
    for entry in sorted(member_totals.values(), key=lambda x: x["last_name"]):
        total = entry["tithe"] + entry["combined"]
        rows.append([entry["name"], entry["tithe"], entry["combined"], total])

    truncated = False
    if len(rows) > REPORT_ROW_LIMIT:
        rows = rows[:REPORT_ROW_LIMIT]
        truncated = True
        rows.append(["… truncated", "", "", f"Showing first {REPORT_ROW_LIMIT} members"])

    total_tithe = sum(entry["tithe"] for entry in member_totals.values())
    total_combined = sum(entry["combined"] for entry in member_totals.values())
    tithe_lines = [
        {"label": entry["name"], "church": "", "amount": entry["tithe"]}
        for entry in sorted(member_totals.values(), key=lambda x: x["last_name"])
        if entry["tithe"] > 0
    ]
    combined_lines = [
        {"label": entry["name"], "church": "", "amount": entry["combined"]}
        for entry in sorted(member_totals.values(), key=lambda x: x["last_name"])
        if entry["combined"] > 0
    ]
    statement = _statement(
        kpis=[
            {"label": "Tithe", "value": total_tithe, "tone": "primary"},
            {"label": "Combined offering", "value": total_combined, "tone": "accent"},
            {
                "label": "Total giving",
                "value": total_tithe + total_combined,
                "tone": "success",
            },
        ],
        sections=[
            {
                "id": "tithe-members",
                "title": "Tithe by member",
                "total": total_tithe,
                "lines": tithe_lines[:REPORT_ROW_LIMIT],
                "empty": "No tithe recorded in this period.",
            },
            {
                "id": "combined-members",
                "title": "Combined offering by member",
                "total": total_combined,
                "lines": combined_lines[:REPORT_ROW_LIMIT],
                "empty": "No combined offering in this period.",
            },
        ],
        notes=(
            [f"Display capped at {REPORT_ROW_LIMIT} members per section. Export for full detail."]
            if truncated
            else []
        ),
    )

    return {
        "title": "Tithe & Offering Report",
        "headers": headers,
        "rows": rows,
        "truncated": truncated,
        "statement": statement,
        "summary": {
            "tithe": total_tithe,
            "combined": total_combined,
            "member_count": len(member_totals),
        },
    }


def _transfer_report(request, start, end, **hierarchy):
    churches = _churches_in_scope(request, **hierarchy)
    transfers = selectors.transfers_in_scope(churches, start, end)

    headers = ["Member", "From", "To", "Status", "Date"]
    qs = transfers.order_by("-transfer_date")
    total_count = qs.count()
    truncated = total_count > REPORT_ROW_LIMIT
    rows = [
        [
            t.member.full_name,
            t.from_church.name,
            t.to_church.name,
            t.status,
            t.transfer_date,
        ]
        for t in qs[:REPORT_ROW_LIMIT]
    ]
    if truncated:
        rows.append(["… truncated", "", "", "", f"Showing {REPORT_ROW_LIMIT} of {total_count}"])
    return {"title": "Member Transfers", "headers": headers, "rows": rows, "truncated": truncated}


def _attendance_summary(request, start, end, **hierarchy):
    churches = _churches_in_scope(request, **hierarchy)
    events = selectors.attendance_events_in_scope(churches, start, end)
    headers = ["Event", "Type", "Date", "Present", "Total"]
    total_count = events.count()
    truncated = total_count > REPORT_ROW_LIMIT
    rows = [
        [
            event.title,
            event.get_event_type_display(),
            event.event_date,
            event.present_count,
            event.total_count,
        ]
        for event in events[:REPORT_ROW_LIMIT]
    ]
    if truncated:
        rows.append(["… truncated", "", "", "", f"Showing {REPORT_ROW_LIMIT} of {total_count}"])
    return {"title": "Attendance Summary", "headers": headers, "rows": rows, "truncated": truncated}


def _hierarchy_rollup(request, start, end, **hierarchy):
    """District-level tithe and offering roll-up for overseers."""
    if not can_view_all_churches(request.user):
        return {"title": "District Roll-up", "headers": [], "rows": []}

    churches = _churches_in_scope(request, **hierarchy)
    church_rows = selectors.church_district_rows(churches)
    if not church_rows:
        return {"title": "District Roll-up", "headers": ["District", "Churches", "Tithe", "Combined", "Total"], "rows": []}

    church_ids = [r["id"] for r in church_rows]
    district_meta = {}
    for r in church_rows:
        d_id = r["district_id"]
        if d_id not in district_meta:
            district_meta[d_id] = {"name": r["district__name"], "church_count": 0}
        district_meta[d_id]["church_count"] += 1

    line_aggs = selectors.district_tithe_combined_aggregates(church_ids, start, end)

    amounts = {d_id: {"tithe": Decimal("0"), "combined": Decimal("0")} for d_id in district_meta}
    for row in line_aggs:
        d_id = row["transaction__church__district_id"]
        if d_id not in amounts:
            continue
        amount = abs(row["total"] or Decimal("0"))
        if row["account__account_type"] == "TITHE":
            amounts[d_id]["tithe"] += amount
        else:
            amounts[d_id]["combined"] += amount

    headers = ["District", "Churches", "Tithe", "Combined", "Total"]
    rows = []
    for d_id, meta in district_meta.items():
        tithe = amounts[d_id]["tithe"]
        combined = amounts[d_id]["combined"]
        rows.append([meta["name"], meta["church_count"], tithe, combined, tithe + combined])

    rows.sort(key=lambda r: r[4], reverse=True)
    return {"title": "District Roll-up", "headers": headers, "rows": rows}


def _payroll_summary(request, start, end, **hierarchy):
    from payroll.services import hierarchy_payroll_rollup

    churches = _churches_in_scope(request, **hierarchy)
    year = end.year
    month = end.month if start.month == end.month and start.year == end.year else None
    rows_data = hierarchy_payroll_rollup(request.user, year=year, month=month)
    church_names = selectors.church_names_set(churches)
    rows_data = [r for r in rows_data if r["church"] in church_names]

    headers = ["Church", "District", "Runs", "Gross", "Net", "Employer Cost"]
    rows = [
        [r["church"], r["district"], r["runs"], r["gross"], r["net"], r["employer_cost"]]
        for r in rows_data
    ]
    return {"title": "Payroll Summary", "headers": headers, "rows": rows}


def _flag_enabled(raw) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _quantize(value):
    from transactions.services import _quantize_currency
    return _quantize_currency(value or Decimal("0"))


def _account_activity_lines(lines, account_types):
    """Period lines grouped by account and church; amounts as positive activity."""
    rows = (
        lines.filter(account__account_type__in=account_types)
        .values("account_id", "account__name", "transaction__church__name")
        .annotate(total=Sum("amount"))
        .order_by("account__name", "transaction__church__name")
    )
    detail = []
    for row in rows:
        amount = abs(_quantize(row["total"] or Decimal("0")))
        if amount == 0:
            continue
        detail.append(
            {
                "label": row["account__name"],
                "church": row["transaction__church__name"] or "",
                "amount": amount,
                "account_id": str(row.get("account_id") or ""),
            }
        )
    return detail


def _statement(*, kpis, sections, notes=None, balanced=None, layout="amount"):
    return {
        "kpis": kpis,
        "sections": sections,
        "notes": notes or [],
        "balanced": balanced,
        "layout": layout,
    }


def _lines_for_churches(churches, end, start=None):
    return selectors.lines_for_churches(churches, end, start=start)


def _account_balances(churches, end, start=None):
    """
    Return {account_id: {account, balance, church_name}} via DB aggregation.

    Balance is the signed sum of line amounts (debit-positive convention used by GL).
    """
    aggregates = selectors.account_balance_aggregates(churches, end, start=start)
    account_ids = {row["account_id"] for row in aggregates}
    accounts = selectors.accounts_by_ids(account_ids)

    balances = {}
    for row in aggregates:
        acc_id = row["account_id"]
        account = accounts.get(acc_id)
        if not account:
            continue
        balances[acc_id] = {
            "account": account,
            "church_name": row["transaction__church__name"],
            "balance": row["balance"] or Decimal("0"),
        }
    return balances


def _trial_balance(request, start, end, show_zeros=False, **hierarchy):
    churches = _churches_in_scope(request, **hierarchy)
    balances = _account_balances(churches, end)
    show_zeros = _flag_enabled(show_zeros)
    headers = ["Church", "Account", "Type", "Debit", "Credit"]
    rows = []
    total_debit = Decimal("0")
    total_credit = Decimal("0")
    for entry in sorted(balances.values(), key=lambda x: (x["church_name"], x["account"].name)):
        bal = _quantize(entry["balance"])
        if bal == 0 and not show_zeros:
            continue
        debit = bal if bal > 0 else Decimal("0")
        credit = abs(bal) if bal < 0 else Decimal("0")
        total_debit += debit
        total_credit += credit
        rows.append([
            entry["church_name"],
            entry["account"].name,
            entry["account"].get_account_type_display(),
            debit,
            credit,
        ])
    rows.append(["", "TOTAL", "", total_debit, total_credit])
    churches = {}
    for row in rows[:-1]:
        church_name, account_name, acc_type, debit, credit = row
        bucket = churches.setdefault(
            church_name, {"lines": [], "debit": Decimal("0"), "credit": Decimal("0")}
        )
        bucket["lines"].append(
            {
                "label": account_name,
                "account_type": acc_type,
                "debit": debit,
                "credit": credit,
            }
        )
        bucket["debit"] += debit
        bucket["credit"] += credit
    sections = []
    for index, (church_name, bucket) in enumerate(churches.items()):
        sections.append(
            {
                "id": f"tb-{index}",
                "title": church_name or "Church",
                "total": bucket["debit"],
                "total_credit": bucket["credit"],
                "lines": bucket["lines"],
                "empty": "No balances for this church.",
                "layout": "trial_balance",
            }
        )
    difference = _quantize(total_debit - total_credit)
    statement = _statement(
        kpis=[
            {"label": "Total debit", "value": total_debit, "tone": "primary"},
            {"label": "Total credit", "value": total_credit, "tone": "accent"},
            {
                "label": "Difference",
                "value": difference,
                "tone": "success" if difference == 0 else "danger",
            },
        ],
        sections=sections,
        notes=[
            "Debits equal credits when the books are in balance. Click a church "
            "to view account-level debit and credit balances as of period end. "
            + (
                "Zero-net accounts are included."
                if show_zeros
                else "Accounts with a zero net balance are omitted."
            ),
        ],
        balanced=difference == 0,
        layout="trial_balance",
    )
    return {
        "title": "Trial Balance",
        "headers": headers,
        "rows": rows,
        "summary": {"total_debit": total_debit, "total_credit": total_credit},
        "show_zeros": show_zeros,
        "statement": statement,
    }


def _operating_surplus(balances):
    """Unclosed operating surplus as of the same balances used by the Balance Sheet.

    Restricted funds stay on the Balance Sheet and are excluded here.
    """
    signed = Decimal("0")
    for entry in balances.values():
        if statement_role(entry["account"].account_type) in {
            ROLE_OPERATING_INCOME,
            ROLE_OPERATING_EXPENSE,
        }:
            signed += _quantize(entry["balance"])
    return _quantize(-signed)


def _balance_sheet_types(section_name):
    types = set()
    for name, groups in BALANCE_SHEET_GROUPS:
        if name != section_name:
            continue
        for _group_name, account_types in groups:
            types |= set(account_types)
    return types


def _prior_as_of(end):
    """Same calendar day one year earlier, clamped for 29 February."""
    try:
        return date(end.year - 1, end.month, end.day)
    except ValueError:
        return date(end.year - 1, end.month, 28)


def _balance_sheet_account_lines(balances, prior_balances, account_types):
    catalog = {}
    for source in (balances, prior_balances):
        for entry in source.values():
            if entry["account"].account_type in account_types:
                catalog[entry["account"].pk] = entry
    lines = []
    total = Decimal("0")
    prior_total = Decimal("0")
    ordered = sorted(
        catalog.values(),
        key=lambda x: (
            x["account"].code or "~~~~",
            x["account"].name,
            x["church_name"],
        ),
    )
    for entry in ordered:
        account = entry["account"]
        current = balances.get(account.pk)
        prior = prior_balances.get(account.pk)
        display = (
            balance_sheet_amount(account.account_type, _quantize(current["balance"]))
            if current
            else Decimal("0")
        )
        prior_display = (
            balance_sheet_amount(account.account_type, _quantize(prior["balance"]))
            if prior
            else Decimal("0")
        )
        display = _quantize(display)
        prior_display = _quantize(prior_display)
        if display == 0 and prior_display == 0:
            continue
        total += display
        prior_total += prior_display
        lines.append(
            {
                "label": account.name,
                "code": account.code or "",
                "church": entry["church_name"],
                "amount": display,
                "prior_amount": prior_display,
                "account_id": str(account.pk),
                "kind": "account",
            }
        )
    return lines, _quantize(total), _quantize(prior_total)


def _balance_sheet_section(section_id, title, lines, total, prior_total, empty):
    return {
        "id": section_id,
        "title": title,
        "total": total,
        "prior_total": prior_total,
        "total_label": f"Total {title}",
        "lines": lines,
        "empty": empty,
        "layout": "balance_sheet",
    }


def _balance_sheet(request, start, end, **hierarchy):
    churches = _churches_in_scope(request, **hierarchy)
    balances = _account_balances(churches, end)
    prior_end = _prior_as_of(end)
    prior_balances = _account_balances(churches, prior_end)
    headers = ["Section", "Account", "Church", "Balance", "Prior balance"]
    rows = []
    unclassified = []
    for entry in balances.values():
        if statement_role(entry["account"].account_type) is None and _quantize(entry["balance"]) != 0:
            unclassified.append(entry["account"].name)

    asset_types = _balance_sheet_types("Assets")
    liability_types = _balance_sheet_types("Liabilities")
    fund_types = _balance_sheet_types("Net assets")
    asset_lines, assets, prior_assets = _balance_sheet_account_lines(
        balances, prior_balances, asset_types
    )
    liability_lines, liabilities, prior_liabilities = _balance_sheet_account_lines(
        balances, prior_balances, liability_types
    )
    fund_lines, funds, prior_funds = _balance_sheet_account_lines(
        balances, prior_balances, fund_types
    )
    surplus = _operating_surplus(balances)
    prior_surplus = _operating_surplus(prior_balances)
    net_assets = _quantize(funds + surplus)
    prior_net_assets = _quantize(prior_funds + prior_surplus)
    equity_lines = []
    if fund_lines:
        equity_lines.append(
            {
                "label": "Restricted funds",
                "code": "",
                "church": "",
                "amount": None,
                "prior_amount": None,
                "kind": "group",
            }
        )
        equity_lines.extend(fund_lines)
    equity_lines.append(
        {
            "label": "Current Year Earnings (Net Income)",
            "code": "",
            "church": "",
            "amount": surplus,
            "prior_amount": prior_surplus,
            "kind": "earnings",
        }
    )

    sections = [
        _balance_sheet_section(
            "bs-assets",
            "Assets",
            asset_lines,
            assets,
            prior_assets,
            "No asset balances at period end.",
        ),
        _balance_sheet_section(
            "bs-liabilities",
            "Liabilities",
            liability_lines,
            liabilities,
            prior_liabilities,
            "No liability balances at period end.",
        ),
        _balance_sheet_section(
            "bs-equity",
            "Equity",
            equity_lines,
            net_assets,
            prior_net_assets,
            "No equity balances at period end.",
        ),
    ]
    for section in sections:
        for line in section["lines"]:
            rows.append(
                [
                    section["title"],
                    line["label"],
                    line.get("church", ""),
                    line.get("amount"),
                    line.get("prior_amount"),
                ]
            )
        rows.append(
            [
                section["title"],
                section["total_label"],
                "",
                section["total"],
                section["prior_total"],
            ]
        )

    claims = _quantize(liabilities + net_assets)
    prior_claims = _quantize(prior_liabilities + prior_net_assets)
    rows.append(["", "Total liabilities and equity", "", claims, prior_claims])
    difference = _quantize(assets - claims)
    notes = [
        "Figures are as of the period end date, with the same date one year earlier "
        "for comparison. Current Year Earnings is unclosed operating income minus "
        "expense. Restricted funds are held for their purpose and are not included "
        "in earnings. Year-end close into a retained-earnings account is not implemented.",
    ]
    if unclassified:
        notes.append(
            "Unclassified accounts with a balance: " + ", ".join(sorted(set(unclassified))) + "."
        )
    statement = _statement(
        kpis=[
            {"label": "Assets", "value": assets, "tone": "primary"},
            {"label": "Liabilities", "value": liabilities, "tone": "warning"},
            {"label": "Equity", "value": net_assets, "tone": "accent"},
        ],
        sections=sections,
        notes=notes,
        balanced=difference == 0 and not unclassified,
        layout="balance_sheet",
    )
    statement["as_of"] = True
    statement["prior_as_of"] = prior_end
    statement["columns"] = {
        "left": sections[0],
        "right": [sections[1], sections[2]],
        "left_total": {
            "label": "Total assets",
            "amount": assets,
            "prior_amount": prior_assets,
        },
        "right_total": {
            "label": "Total liabilities and equity",
            "amount": claims,
            "prior_amount": prior_claims,
        },
    }
    statement["footer_totals"] = [
        {"label": "Total assets", "amount": assets},
        {"label": "Total liabilities and equity", "amount": claims, "emphasis": True},
        {"label": "Difference", "amount": difference},
    ]
    summary = {
        "Assets": assets,
        "Liabilities": liabilities,
        "Net assets": net_assets,
        "Funds": funds,
        "Surplus": surplus,
        "Difference": difference,
    }
    return {
        "title": "Statement of Financial Position",
        "headers": headers,
        "rows": rows,
        "summary": summary,
        "statement": statement,
    }


def _income_statement(request, start, end, **hierarchy):
    """
    Period activity for income, restricted funds, and expense accounts.

    Income accounts are credit-normal (negative line sums); expense accounts are
    debit-normal (positive). Amounts are shown as positive activity figures.
    Restricted funds are listed and excluded from surplus.
    """
    churches = _churches_in_scope(request, **hierarchy)
    balances = _account_balances(churches, end, start=start)
    headers = ["Category", "Account", "Church", "Amount"]
    rows = []
    total_income = Decimal("0")
    total_fund = Decimal("0")
    total_expense = Decimal("0")
    for entry in sorted(balances.values(), key=lambda x: x["account"].name):
        acc_type = entry["account"].account_type
        bal = _quantize(entry["balance"])
        if acc_type in OPERATING_INCOME_TYPES:
            amount = abs(bal)
            total_income += amount
            rows.append(
                ["Income", entry["account"].name, entry["church_name"], amount, str(entry["account"].pk)]
            )
        elif acc_type in FUND_TYPES:
            amount = abs(bal)
            total_fund += amount
            rows.append(
                [
                    "Fund receipts",
                    entry["account"].name,
                    entry["church_name"],
                    amount,
                    str(entry["account"].pk),
                ]
            )
        elif acc_type in EXPENSE_TYPES:
            amount = abs(bal)
            total_expense += amount
            rows.append(
                ["Expense", entry["account"].name, entry["church_name"], amount, str(entry["account"].pk)]
            )
    net = total_income - total_expense
    rows.append(["", "Total Income", "", total_income])
    rows.append(["", "Total fund receipts", "", total_fund])
    rows.append(["", "Total Expense", "", total_expense])
    rows.append(["", "Net Surplus / (Deficit)", "", net])

    def _detail_lines(category):
        return [
            {
                "label": row[1],
                "church": row[2],
                "amount": row[3],
                "account_id": str(row[4]) if len(row) > 4 and row[4] else "",
            }
            for row in rows
            if row[0] == category
        ]

    statement = _statement(
        kpis=[
            {"label": "Total income", "value": total_income, "tone": "success"},
            {"label": "Total expense", "value": total_expense, "tone": "danger"},
            {
                "label": "Net surplus / (deficit)",
                "value": net,
                "tone": "success" if net >= 0 else "danger",
            },
        ],
        sections=[
            {
                "id": "is-income",
                "title": "Income",
                "total": total_income,
                "lines": _detail_lines("Income"),
                "empty": "No income activity in this period.",
            },
            {
                "id": "is-funds",
                "title": "Fund receipts",
                "total": total_fund,
                "lines": _detail_lines("Fund receipts"),
                "empty": "No restricted-fund activity in this period.",
            },
            {
                "id": "is-expense",
                "title": "Expenses",
                "total": total_expense,
                "lines": _detail_lines("Expense"),
                "empty": "No expense activity in this period.",
            },
        ],
        notes=[
            "Figures are period activity shown as positive amounts. Income accounts "
            "are credit-normal; expense accounts are debit-normal. Fund receipts "
            "(Welfare Fund and Combined Retention) are excluded from net surplus so "
            "it matches Current Year Earnings on the Balance Sheet. Surplus is not "
            "the cash in the till — count cash separately. Click an account "
            "name for posted journal detail.",
        ],
    )
    statement["footer_totals"] = [
        {"label": "Total income", "amount": total_income},
        {"label": "Total fund receipts", "amount": total_fund},
        {"label": "Total expense", "amount": total_expense},
        {"label": "Net surplus / (deficit)", "amount": net, "emphasis": True},
    ]
    from reports.profit_loss_grid import build_profit_loss_grid

    return {
        "title": "Income Statement",
        "headers": headers,
        "rows": rows,
        "summary": {
            "income": total_income,
            "fund_receipts": total_fund,
            "expense": total_expense,
            "net": net,
        },
        "statement": statement,
        "profit_loss_grid": build_profit_loss_grid(churches, start, end),
    }


def _cash_position(request, start, end, **hierarchy):
    churches = _churches_in_scope(request, **hierarchy)
    balances = _account_balances(churches, end)
    headers = ["Church", "Account", "Type", "Balance"]
    rows = []
    total = Decimal("0")
    till_total = Decimal("0")
    bank_total = Decimal("0")
    for entry in sorted(balances.values(), key=lambda x: (x["church_name"], x["account"].name)):
        if entry["account"].account_type not in {"CASH", "BANK"}:
            continue
        bal = _quantize(entry["balance"])
        total += bal
        if entry["account"].account_type == "CASH":
            till_total += bal
        else:
            bank_total += bal
        rows.append([
            entry["church_name"],
            entry["account"].name,
            entry["account"].get_account_type_display(),
            bal,
        ])
    rows.append(["", "Total Cash & Bank", "", total])
    detail_lines = [
        {
            "label": row[1],
            "church": row[0],
            "amount": row[3],
        }
        for row in rows[:-1]
    ]
    kpis = [
        {"label": "Till & petty (cash)", "value": till_total, "tone": "primary"},
        {"label": "Bank", "value": bank_total, "tone": "primary"},
        {"label": "Cash & bank total", "value": total, "tone": "success"},
    ]
    notes = [
        "Balances as of period end for CASH and BANK accounts (approved, non-voided journals).",
        "Count the till against Cash (and Petty Cash). Confirm bank with Bank Reconciliation — equipment purchases reduce cash and stay on the balance sheet as assets.",
        "Net surplus is not the cash in the tin.",
    ]
    church_list = list(churches)
    if len(church_list) == 1:
        from transactions.selectors import latest_cash_count

        last = latest_cash_count(church_list[0])
        if last:
            kpis.append(
                {
                    "label": f"Last till count ({last.count_date})",
                    "value": last.variance_total,
                    "tone": "success" if last.is_balanced else "warning",
                }
            )
            notes.append(
                f"Latest cash count on {last.count_date}: till variance "
                f"{last.variance_cash}."
            )
    statement = _statement(
        kpis=kpis,
        sections=[
            {
                "id": "cash-bank",
                "title": "Cash and bank accounts",
                "total": total,
                "lines": detail_lines,
                "empty": "No cash or bank balances at period end.",
            }
        ],
        notes=notes,
    )
    return {
        "title": "Cash & Bank Position",
        "headers": headers,
        "rows": rows,
        "summary": {"total": total, "till": till_total, "bank": bank_total},
        "statement": statement,
    }


def _eoy_month_windows(start: date, end: date):
    """Yield (month_start, month_end, label) for each calendar month overlapping the range."""
    cursor = start.replace(day=1)
    while cursor <= end:
        last_dom = monthrange(cursor.year, cursor.month)[1]
        month_end = min(end, date(cursor.year, cursor.month, last_dom))
        month_start = max(start, cursor)
        yield month_start, month_end, cursor.strftime("%B %Y")
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)


def _monthly_giving_breakdown(request, start, end, **hierarchy):
    lines = []
    tithe_total = Decimal("0")
    combined_total = Decimal("0")
    for month_start, month_end, label in _eoy_month_windows(start, end):
        txns = _transactions_in_scope(request, month_start, month_end, **hierarchy)
        period_lines = selectors.transaction_lines_for_transactions(txns)
        tithe = abs(selectors.sum_line_amount_for_type(period_lines, "TITHE") or Decimal("0"))
        combined = abs(selectors.sum_line_amount_for_type(period_lines, "COMBINED") or Decimal("0"))
        tithe_total += tithe
        combined_total += combined
        lines.append(
            {
                "label": label,
                "church": "",
                "amount": tithe + combined,
                "tithe": tithe,
                "combined": combined,
            }
        )
    return lines, tithe_total, combined_total


def _eoy_membership_snapshot(request, start, end, **hierarchy):
    members = _members_in_scope(request, **hierarchy)
    churches = _churches_in_scope(request, **hierarchy)
    active = members.filter(
        is_active=True,
        membership_status=MembershipStatus.ACTIVE,
    ).count()
    transfer_count = selectors.transfers_in_scope(churches, start, end).count()
    present_total = (
        selectors.attendance_events_in_scope(churches, start, end).aggregate(
            total=Sum("present_count")
        )["total"]
        or 0
    )
    return [
        {"label": "Members on roll", "church": "", "amount": members.count()},
        {"label": "Active members", "church": "", "amount": active},
        {"label": "Transfers (period)", "church": "", "amount": transfer_count},
        {"label": "Attendance present (period)", "church": "", "amount": present_total},
    ]


def _statement_sections_prefixed(sections, id_prefix, title_prefix=""):
    out = []
    for section in sections:
        item = dict(section)
        item["id"] = f"{id_prefix}-{item.get('id', 'sec')}"
        if title_prefix:
            item["title"] = f"{title_prefix}{item['title']}"
        out.append(item)
    return out


def _end_of_year_detailed(request, start, end, eoy_sections=None, **hierarchy):
    import sys
    from reports.eoy_builder import build_end_of_year_detailed

    return build_end_of_year_detailed(
        services=sys.modules[__name__],
        request=request,
        start=start,
        end=end,
        eoy_sections=eoy_sections,
        **hierarchy,
    )


def _asset_register_report(request, start, end, **hierarchy):
    from assets.services import report_asset_register
    return report_asset_register(request, start, end, **hierarchy)


def _depreciation_schedule_report(request, start, end, **hierarchy):
    from assets.services import report_depreciation_schedule
    return report_depreciation_schedule(request, start, end, **hierarchy)


def _asset_hierarchy_rollup_report(request, start, end, **hierarchy):
    from assets.services import report_asset_hierarchy_rollup
    return report_asset_hierarchy_rollup(request, start, end, **hierarchy)


def _welfare_register_report(request, start, end, **hierarchy):
    from remittance import selectors as welfare_selectors

    churches = _churches_in_scope(request, **hierarchy)
    church_list = list(churches)
    contributions = selectors.welfare_contributions_in_scope(churches, start, end)
    cases = selectors.welfare_cases_in_scope(churches, start, end)

    contributed = selectors.welfare_contribution_total(contributions) or Decimal("0")
    disbursed = selectors.welfare_disbursed_total(cases) or Decimal("0")
    pending = cases.filter(status__in=("PENDING", "UNDER_REVIEW")).count()
    approved_awaiting = cases.filter(status="APPROVED").count()

    fund_balance = welfare_selectors.welfare_fund_balance_total_for_churches(churches)

    headers = ["Date", "Member", "Type", "Reference", "Amount", "Status"]
    rows = []
    contrib_qs = contributions.order_by("-contribution_date")
    case_qs = cases.order_by("-created_at")
    contrib_total = contrib_qs.count()
    case_total = case_qs.count()
    half = REPORT_ROW_LIMIT // 2
    truncated = contrib_total > half or case_total > half

    for row in contrib_qs[:half]:
        rows.append([
            row.contribution_date,
            row.member.full_name if row.member else "Anonymous",
            "Contribution",
            row.transaction.reference if row.transaction else "",
            row.amount,
            "Posted",
        ])
    for case in case_qs[:half]:
        rows.append([
            case.created_at.date(),
            case.member.full_name,
            case.get_assistance_type_display(),
            case.case_number,
            case.amount_approved or case.amount_requested,
            case.get_status_display(),
        ])
    if truncated:
        rows.append([
            "",
            "… truncated",
            "",
            f"Showing up to {half} contributions and {half} cases",
            "",
            "",
        ])

    summary = {
        "fund_balance": fund_balance,
        "contributions": contributed,
        "disbursed": disbursed,
        "pending_cases": pending,
        "approved_awaiting": approved_awaiting,
        "net_pool_change": contributed - disbursed,
        "church_count": len(church_list),
    }
    return {
        "title": "Welfare Register",
        "summary": summary,
        "headers": headers,
        "rows": rows,
        "truncated": truncated,
    }


def _settlement_register_report(request, start, end, **hierarchy):
    from remittance.period_pack import build_settlement_period_pack

    churches = list(
        _churches_in_scope(request, **hierarchy).select_related(
            "district__zone__conference__union__general_conference"
        )
    )
    pack = build_settlement_period_pack(
        start=start,
        end=end,
        churches=churches,
    )
    pack["title"] = "Settlement Register"
    return pack


def _campaign_register_report(request, start, end, campaign_kind="DISTRICT_FUNERAL", **hierarchy):
    from contributions.services import build_campaign_register, resolve_campaign_register_kind

    churches = _churches_in_scope(request, **hierarchy).select_related("district")
    data = build_campaign_register(
        churches,
        start,
        end,
        kind=resolve_campaign_register_kind(campaign_kind),
    )
    summary = data.get("summary") or {}
    lines = []
    for row in data.get("rows") or []:
        if not row or str(row[0]).startswith("…"):
            continue
        raised = row[7] if len(row) > 7 else Decimal("0")
        lines.append({"label": str(row[2]), "church": str(row[0]), "amount": raised})
    data["statement"] = _statement(
        kpis=[
            {"label": "Raised", "value": summary.get("raised", Decimal("0")), "tone": "primary"},
            {"label": "Remitted", "value": summary.get("remitted", Decimal("0")), "tone": "accent"},
            {
                "label": "Campaigns",
                "value": summary.get("campaign_count", 0),
                "tone": "success",
                "format": "integer",
            },
        ],
        sections=[
            {
                "id": "campaign-raised",
                "title": "Campaign collections",
                "total": summary.get("raised", Decimal("0")),
                "lines": lines[:REPORT_ROW_LIMIT],
                "empty": "No campaigns in this period.",
            }
        ],
        notes=["Outstanding = raised minus remitted where applicable."],
    )
    return data


def _budget_vs_actual_report(request, start, end, **hierarchy):
    from budgets.services import budget_kpis, budget_summary, export_budget_table

    churches = list(_churches_in_scope(request, **hierarchy))
    if not churches:
        return {
            "title": "Budget vs Actual",
            "headers": ["Church", "Account", "Type", "Level", "Department", "Budgeted", "Actual", "Variance", "Status"],
            "rows": [],
            "summary": {},
        }

    year = end.year
    all_rows = []
    for church in churches:
        for row in budget_summary(church=church, year=year, level="CHURCH"):
            all_rows.append({**row, "church_name": church.name})

    kpis = budget_kpis(all_rows)
    if len(churches) == 1:
        scope_label = churches[0].name
        payload = export_budget_table(all_rows, year, scope_label)
        return {
            "title": payload["title"],
            "subtitle": payload["subtitle"],
            "summary": kpis,
            "headers": payload["headers"],
            "rows": payload["rows"],
        }

    headers = ["Church", "Account", "Type", "Level", "Department", "Budgeted", "Actual", "Variance", "Status"]
    table_rows = []
    for row in all_rows:
        if row.get("tracks_actual", True) and row.get("actual") is not None:
            status = "On track" if row.get("favorable") else "Over budget"
            actual_display = row["actual"]
            variance_display = row["variance"]
        else:
            status = "Allocation"
            actual_display = "N/A"
            variance_display = row["budgeted"]
        table_rows.append([
            row.get("church_name", ""),
            row["account"],
            row.get("account_type", ""),
            row.get("level", ""),
            row.get("department", "") or "—",
            row["budgeted"],
            actual_display,
            variance_display,
            status,
        ])
    return {
        "title": f"Budget vs Actual — {year}",
        "subtitle": f"{len(churches)} churches",
        "summary": kpis,
        "headers": headers,
        "rows": table_rows,
    }


def get_hierarchy_context(user):
    """Dropdown options for hierarchy filters (manageable churches only)."""
    manageable = get_manageable_churches(user)
    ctx = {
        "conferences": selectors.empty_conferences(),
        "zones": selectors.empty_zones(),
        "districts": selectors.empty_districts(),
        "churches": selectors.empty_churches(),
        "can_filter_hierarchy": False,
    }
    if not can_view_all_churches(user):
        ctx["churches"] = manageable
        return ctx

    ids = selectors.manageable_hierarchy_ids(manageable)
    ctx["can_filter_hierarchy"] = True
    ctx["conferences"] = selectors.conferences_by_ids(ids["conference_ids"])
    ctx["zones"] = selectors.zones_by_ids(ids["zone_ids"])
    ctx["districts"] = selectors.districts_by_ids(ids["district_ids"])
    ctx["churches"] = selectors.manageable_churches_ordered(manageable)
    return ctx


DEFAULT_EXPORT_RETENTION_DAYS = 30


def purge_old_export_files(*, days: int = DEFAULT_EXPORT_RETENTION_DAYS) -> int:
    """Delete stored report export files older than ``days``. Keep job/audit rows."""
    from reports.models import ReportExportJob

    cutoff = timezone.now() - timedelta(days=days)
    removed = 0
    jobs = ReportExportJob.objects.filter(updated_at__lt=cutoff).exclude(export_file="")
    for job in jobs.iterator():
        job.export_file.delete(save=False)
        job.export_file = ""
        job.save(update_fields=["export_file", "updated_at"])
        removed += 1
    return removed
