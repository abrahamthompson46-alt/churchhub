"""Budget planning services — variance, rollups, audit, and exports."""

from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError

from budgets import repositories as repo
from budgets import selectors
from church_system.money import quantize_money
from permissions.checks import can_view_all_churches

INCOME_ACCOUNT_TYPES = {"TITHE", "COMBINED", "INCOME", "COMBINED_RETENTION", "WELFARE_FUND"}
EXPENSE_ACCOUNT_TYPES = {"EXPENSE", "SALARY_EXPENSE", "EMPLOYER_SSNIT_EXPENSE", "DEPRECIATION_EXPENSE"}


class BudgetServiceError(Exception):
    pass


def _quantize(amount):
    return quantize_money(amount)


def _account_actual(churches_qs, account, year):
    """Sum approved transaction lines for an account across churches in a year."""
    return selectors.account_actual_for_year(churches_qs, account, year)


def _is_income_type(account_type: str) -> bool:
    return account_type in INCOME_ACCOUNT_TYPES


def status_label_ytd(row) -> str:
    """Plain-language YTD status (income vs expense wording)."""
    if not row.get("tracks_actual", True):
        return "Planned"
    income = _is_income_type(row.get("account_type") or "")
    if row.get("favorable"):
        return "On target" if income else "On track"
    return "Below target" if income else "Over budget"


def status_label_year_end(row) -> str:
    """Plain-language projected year-end status."""
    projected = row.get("projected_favorable")
    if projected is None:
        return ""
    income = _is_income_type(row.get("account_type") or "")
    if projected:
        return "Year-end ok"
    return "Below target (forecast)" if income else "Over budget (forecast)"


def _variance_meta(account_type, budgeted, actual):
    """Return variance and whether the line is favorable for the account type."""
    budgeted = _quantize(budgeted)
    actual = _quantize(actual)
    if account_type in INCOME_ACCOUNT_TYPES:
        variance = actual - budgeted
        favorable = variance >= 0
        over_budget = actual < budgeted
    else:
        variance = budgeted - actual
        favorable = variance >= 0
        over_budget = actual > budgeted
    return {
        "budgeted": budgeted,
        "actual": actual,
        "variance": variance,
        "favorable": favorable,
        "over_budget": over_budget,
        "account_type": account_type,
        "tracks_actual": True,
    }


def log_budget_audit(church, action, user, budget, details=None):
    """Write budget change to the financial audit log."""
    payload = dict(details or {})
    if budget is not None:
        payload.setdefault("budget_id", str(budget.pk))
        payload.setdefault("level", budget.level)
        payload.setdefault("year", budget.year)
        payload.setdefault("account", budget.account.name)
        payload.setdefault("amount", str(budget.amount))
    repo.create_budget_audit(
        church=church,
        action=action,
        user=user,
        details=payload,
    )


def budgets_for_scope(
    church=None,
    year=None,
    level="CHURCH",
    district=None,
    conference=None,
    plan=None,
    adopted_only=False,
):
    return selectors.budgets_for_scope_qs(
        church=church,
        year=year,
        level=level,
        district=district,
        conference=conference,
        plan=plan,
        adopted_only=adopted_only,
    )


def budgets_for_church(church, year=None, level="CHURCH"):
    return budgets_for_scope(church=church, year=year, level=level)


def _churches_for_budget(budget):
    return selectors.churches_for_budget_qs(budget)


def budget_line_variance(budget, *, actual_override=None):
    """Compute variance row for a single budget line."""
    account = budget.account
    if budget.level == "DEPARTMENT":
        return {
            "budget_id": budget.pk,
            "account": account.name,
            "account_type": account.account_type,
            "department": budget.department.name if budget.department_id else "",
            "level": budget.get_level_display(),
            "budgeted": _quantize(budget.amount),
            "actual": None,
            "variance": _quantize(budget.amount),
            "favorable": True,
            "over_budget": False,
            "tracks_actual": False,
            "notes": budget.notes,
        }

    if actual_override is not None:
        actual = _quantize(actual_override)
    else:
        churches = _churches_for_budget(budget)
        actual = _quantize(_account_actual(churches, account, budget.year))
    meta = _variance_meta(account.account_type, budget.amount, actual)
    return {
        "budget_id": budget.pk,
        "account_id": account.pk,
        "account": account.name,
        "account_type": account.account_type,
        "department": budget.department.name if budget.department_id else "",
        "level": budget.get_level_display(),
        "notes": budget.notes,
        **meta,
    }


def budget_summary(
    church,
    year,
    level="CHURCH",
    district=None,
    conference=None,
    *,
    plan=None,
    adopted_only=False,
):
    """Budget vs actual rows for a scope."""
    budgets = list(
        budgets_for_scope(
            church=church,
            year=year,
            level=level,
            district=district,
            conference=conference,
            plan=plan,
            adopted_only=adopted_only,
        )
    )
    if not budgets:
        return []
    churches = _churches_for_budget(budgets[0])
    account_ids = [b.account_id for b in budgets if b.level != "DEPARTMENT"]
    actual_map = selectors.account_actuals_for_year(churches, account_ids, year)
    return [
        budget_line_variance(
            b,
            actual_override=actual_map.get(b.account_id)
            if b.level != "DEPARTMENT"
            else None,
        )
        for b in budgets
    ]


def budget_kpis(rows):
    """Aggregate KPIs from variance rows, split by income vs expense."""
    tracked = [r for r in rows if r.get("tracks_actual", True)]
    income_rows = [r for r in tracked if r.get("account_type") in INCOME_ACCOUNT_TYPES]
    expense_rows = [r for r in tracked if r.get("account_type") not in INCOME_ACCOUNT_TYPES]
    total_budgeted = sum(r["budgeted"] for r in rows)
    total_actual = sum(r["actual"] for r in tracked if r["actual"] is not None)
    total_variance = sum(
        r["variance"] for r in tracked if r["actual"] is not None
    )
    income_budgeted = sum(r["budgeted"] for r in income_rows)
    income_actual = sum(r["actual"] or 0 for r in income_rows)
    expense_budgeted = sum(r["budgeted"] for r in expense_rows)
    expense_actual = sum(r["actual"] or 0 for r in expense_rows)
    return {
        "line_count": len(rows),
        "tracked_count": len(tracked),
        "total_budgeted": _quantize(total_budgeted),
        "total_actual": _quantize(total_actual),
        "total_variance": _quantize(total_variance),
        "over_budget_count": sum(1 for r in tracked if r.get("over_budget")),
        "department_allocation_total": _quantize(
            sum(r["budgeted"] for r in rows if not r.get("tracks_actual", True))
        ),
        "income_budgeted": _quantize(income_budgeted),
        "income_actual": _quantize(income_actual),
        "expense_budgeted": _quantize(expense_budgeted),
        "expense_actual": _quantize(expense_actual),
        "income_below_count": sum(1 for r in income_rows if r.get("over_budget")),
        "expense_over_count": sum(1 for r in expense_rows if r.get("over_budget")),
    }


def _year_progress_factor(year, *, as_of=None):
    """Fraction of the calendar year elapsed (day-of-year / days-in-year)."""
    import calendar

    from django.utils import timezone

    today = as_of or timezone.localdate()
    if today.year < year:
        return Decimal("0")
    if today.year > year:
        return Decimal("1")
    days_in_year = Decimal(calendar.isleap(year) and 366 or 365)
    day = Decimal(max(today.timetuple().tm_yday, 1))
    if days_in_year <= 0:
        return Decimal("1")
    # Keep extra precision — quantizing to money would distort extrapolation (e.g. 74/365 → 0.20).
    return (day / days_in_year).quantize(Decimal("0.0001"))


def year_progress_percent(year, *, as_of=None):
    """Human-readable progress percent for forecast footnotes (0–100)."""
    frac = _year_progress_factor(year, as_of=as_of)
    if frac <= 0:
        return 0
    return int((frac * Decimal("100")).quantize(Decimal("1")))


def attach_forecast(rows, year, *, income_rolling_map=None):
    """
    Add projected full-year actuals.

    Income: annualize last 13 weeks when rolling data exists, else linear YTD.
    Expense: linear YTD extrapolation by day-of-year.
    """
    income_rolling_map = income_rolling_map or {}
    progress = _year_progress_factor(year)
    enriched = []
    for row in rows:
        item = dict(row)
        if not row.get("tracks_actual", True) or row.get("actual") is None:
            item["forecast"] = None
            item["forecast_variance"] = None
            item["projected_favorable"] = None
            item["forecast_method"] = ""
        elif progress <= 0:
            item["forecast"] = row["budgeted"]
            item["forecast_variance"] = Decimal("0.00")
            item["projected_favorable"] = True
            item["forecast_method"] = "budget"
        else:
            account_id = row.get("account_id")
            rolling = None
            if row.get("account_type") in INCOME_ACCOUNT_TYPES and account_id:
                rolling = income_rolling_map.get(account_id)
            if rolling and rolling > 0:
                forecast = _quantize(rolling * Decimal("52") / Decimal("13"))
                item["forecast_method"] = "13w"
            else:
                forecast = _quantize(Decimal(str(row["actual"])) / progress)
                item["forecast_method"] = "ytd"
            item["forecast"] = forecast
            if row.get("account_type") in INCOME_ACCOUNT_TYPES:
                item["forecast_variance"] = _quantize(forecast - row["budgeted"])
            else:
                item["forecast_variance"] = _quantize(row["budgeted"] - forecast)
            item["projected_favorable"] = item["forecast_variance"] >= 0
        item["status_ytd"] = status_label_ytd(item)
        item["status_year_end"] = status_label_year_end(item)
        enriched.append(item)
    return enriched


def income_rolling_map_for_rows(rows, year, level, church=None, district=None, conference=None):
    """Build 13-week actual map for income budget lines in scope."""
    income_ids = [
        r["account_id"]
        for r in rows
        if r.get("tracks_actual", True)
        and r.get("account_id")
        and r.get("account_type") in INCOME_ACCOUNT_TYPES
    ]
    if not income_ids:
        return {}
    budgets = budgets_for_scope(
        church=church,
        year=year,
        level=level,
        district=district,
        conference=conference,
    )
    first = budgets.first()
    if not first:
        return {}
    churches = selectors.churches_for_budget_qs(first)
    return selectors.account_actuals_rolling_weeks(churches, income_ids, weeks=13)


def clone_budgets(
    *,
    source_year,
    target_year,
    level,
    church,
    user,
    district=None,
    conference=None,
):
    """Copy budget lines from source_year to target_year. Skips duplicates."""
    from transactions.models import Budget

    if int(source_year) == int(target_year):
        raise BudgetServiceError("Source and target years must be different.")
    if int(target_year) < 2020 or int(target_year) > 2099:
        raise BudgetServiceError("Target year is out of range.")

    from budgets.workflow import ensure_draft_plan

    source_plan = selectors.control_plan_for_scope_qs(
        church=church,
        year=int(source_year),
        level=level,
        district=district,
        conference=conference,
    ).first()
    if not source_plan:
        raise BudgetServiceError("No adopted budget found for the source year.")
    source = list(source_plan.lines.all())
    target_plan = ensure_draft_plan(
        level=level,
        year=int(target_year),
        church=church,
        user=user,
        district=district,
        conference=conference,
    )
    created = 0
    skipped = 0
    for line in source:
        clone = Budget(
            plan=target_plan,
            level=line.level,
            year=int(target_year),
            church=line.church,
            district=line.district,
            conference=line.conference,
            department=line.department,
            account=line.account,
            amount=line.amount,
            notes=line.notes,
        )
        if duplicate_budget_exists(clone):
            skipped += 1
            continue
        save_budget(clone, user, church or line.church, is_new=True)
        created += 1
    return {"created": created, "skipped": skipped}


def budget_vs_actual(church, year):
    """Backward-compatible wrapper used by transactions.services."""
    rows = budget_summary(church, year, level="CHURCH")
    return [
        {
            "account": row["account"],
            "budgeted": row["budgeted"],
            "actual": row["actual"],
            "variance": row["variance"],
            "favorable": row.get("favorable", row["variance"] >= 0),
            "over_budget": row.get("over_budget", row["variance"] < 0),
            "account_type": row.get("account_type", ""),
        }
        for row in rows
    ]


def export_budget_table(rows, year, scope_label):
    headers = [
        "Account",
        "Type",
        "Level",
        "Department",
        "Budgeted",
        "Actual",
        "Forecast",
        "Variance",
        "Status",
    ]
    table_rows = []
    for row in rows:
        if row.get("tracks_actual", True) and row.get("actual") is not None:
            status = row.get("status_ytd") or status_label_ytd(row)
            if row.get("status_year_end"):
                status = f"{status}; {row['status_year_end']}"
            actual_display = row["actual"]
            variance_display = row["variance"]
            forecast_display = row.get("forecast") if row.get("forecast") is not None else "—"
        else:
            status = "Allocation"
            actual_display = "N/A"
            variance_display = row["budgeted"]
            forecast_display = "—"
        table_rows.append([
            row["account"],
            row.get("account_type", ""),
            row.get("level", ""),
            row.get("department", "") or "—",
            row["budgeted"],
            actual_display,
            forecast_display,
            variance_display,
            status,
        ])
    return {
        "title": f"Budget vs Actual — {year}",
        "subtitle": scope_label,
        "headers": headers,
        "rows": table_rows,
    }


def resolve_budget_scope(request, level="CHURCH"):
    """Resolve church/district/conference for the active planning scope."""
    from church_system.church_scope import get_active_church, get_user_church

    church = get_active_church(request) or get_user_church(request.user)
    district = None
    conference = None
    scope_label = "Church"

    if level == "CHURCH":
        if not church:
            raise BudgetServiceError("Select a church to plan church-level budgets.")
        scope_label = church.name
    elif level == "DEPARTMENT":
        if not church:
            raise BudgetServiceError("Select a church to plan department budgets.")
        scope_label = f"{church.name} — Departments"
    elif level == "DISTRICT":
        if church:
            district = church.district
        elif request.user.church_id:
            district = request.user.church.district
        if not district:
            raise BudgetServiceError("District context is required for district budgets.")
        scope_label = f"District: {district.name}"
    elif level == "CONFERENCE":
        if not can_view_all_churches(request.user):
            raise BudgetServiceError("Conference budgets require hierarchy access.")
        if church:
            conference = church.district.zone.conference
        if not conference:
            raise BudgetServiceError("Select a church in the conference to plan conference budgets.")
        scope_label = f"Conference: {conference.name}"
    else:
        raise BudgetServiceError(f"Unknown budget level: {level}")

    return {
        "church": church,
        "district": district,
        "conference": conference,
        "scope_label": scope_label,
    }


def apply_budget_scope(budget, church=None, district=None, conference=None):
    """Populate FK fields from level and active scope."""
    budget.church = None
    budget.district = None
    budget.conference = None
    budget.department_id = None if budget.level != "DEPARTMENT" else budget.department_id

    if budget.level in {"CHURCH", "DEPARTMENT"}:
        budget.church = church
        if budget.level == "CHURCH":
            budget.department = None
    elif budget.level == "DISTRICT":
        budget.district = district or (church.district if church else None)
    elif budget.level == "CONFERENCE":
        if conference:
            budget.conference = conference
        elif church:
            budget.conference = church.district.zone.conference


def save_budget(budget, user, church, is_new=False, old_amount=None):
    """Persist budget and audit."""
    from budgets.workflow import assert_plan_editable

    audit_church = church or budget.church
    if not audit_church:
        raise BudgetServiceError("Church context is required to save a budget.")
    if budget.plan_id:
        assert_plan_editable(budget.plan)
    repo.save_budget(budget)
    if is_new:
        log_budget_audit(audit_church, "BUDGET_CREATE", user, budget)
    else:
        log_budget_audit(
            audit_church,
            "BUDGET_UPDATE",
            user,
            budget,
            details={"previous_amount": str(old_amount)} if old_amount is not None else None,
        )
    return budget


def budget_has_approved_actuals(budget) -> bool:
    """True when approved transactions exist for this budget line's scope."""
    if budget.level == "DEPARTMENT":
        return False
    churches = _churches_for_budget(budget)
    if not churches.exists():
        return False
    actual = _account_actual(churches, budget.account, budget.year)
    return actual > Decimal("0")


def delete_budget(budget, user, church):
    from budgets.workflow import assert_plan_editable

    if budget.plan_id:
        assert_plan_editable(budget.plan)
    if budget_has_approved_actuals(budget):
        raise BudgetServiceError(
            "Cannot delete a budget line with approved transactions in this year."
        )
    log_budget_audit(church, "BUDGET_DELETE", user, budget)
    repo.delete_budget(budget)


def available_budget_levels(user, church):
    levels = [("CHURCH", "Church"), ("DEPARTMENT", "Department")]
    if church and church.district_id:
        levels.append(("DISTRICT", "District"))
    if can_view_all_churches(user):
        levels.append(("CONFERENCE", "Conference"))
    return levels


def duplicate_budget_exists(budget):
    return selectors.duplicate_budget_exists(budget)


def validate_budget_instance(budget):
    if duplicate_budget_exists(budget):
        raise ValidationError("A budget line already exists for this account, year, and scope.")


def get_editable_budget(request, pk):
    """Load a budget the user may edit/delete within active church context."""
    from django.http import Http404

    from church_system.church_scope import get_active_church, get_user_church

    church = get_active_church(request) or get_user_church(request.user)
    if not church:
        raise BudgetServiceError("Select a church context to manage budgets.")

    budget = selectors.budget_by_pk(pk)
    if not budget:
        raise Http404

    if budget.level in {"CHURCH", "DEPARTMENT"}:
        if budget.church_id != church.pk:
            raise Http404
    elif budget.level == "DISTRICT":
        if budget.district_id != church.district_id:
            raise Http404
    elif budget.level == "CONFERENCE":
        if not can_view_all_churches(request.user):
            raise PermissionDenied("Conference budgets require hierarchy access.")
        if budget.conference_id != church.district.zone.conference_id:
            raise Http404

    from budgets.workflow import assert_plan_editable

    if budget.plan_id:
        assert_plan_editable(budget.plan)
    return budget, church
