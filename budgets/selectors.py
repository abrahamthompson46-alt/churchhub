"""
Read/query helpers for the budgets planning UI.

Budget rows live on transactions.Budget (system of record). This module is
read-only: lists, detail, actuals rollups, and form querysets.
Business rules stay in services; persistence in repositories.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from django.db.models import Q

from members.models import Department
from organization.models import Church
from permissions.checks import can_approve_budgets
from permissions.scoping import get_manageable_churches
from transactions.models import Account, Budget, BudgetPlan, TransactionLine


def budgets_base_qs():
    return Budget.objects.select_related(
        "account", "church", "district", "conference", "department", "plan"
    )


def plans_for_scope_qs(
    *,
    church=None,
    year=None,
    level="CHURCH",
    district=None,
    conference=None,
):
    qs = BudgetPlan.objects.all()
    if year:
        qs = qs.filter(year=year)
    if level:
        qs = qs.filter(level=level)
    if level in {"CHURCH", "DEPARTMENT"} and church:
        qs = qs.filter(church=church)
    elif level == "DISTRICT" and district:
        qs = qs.filter(district=district)
    elif level == "CONFERENCE" and conference:
        qs = qs.filter(conference=conference)
    return qs.order_by("-revision")


def plan_by_pk(pk):
    return BudgetPlan.objects.filter(pk=pk).first()


def church_for_plan_audit(plan):
    if plan.church_id:
        return plan.church
    if plan.district_id:
        church = Church.objects.filter(district_id=plan.district_id).order_by("name").first()
        return church
    if plan.conference_id:
        return Church.objects.filter(district__zone__conference_id=plan.conference_id).order_by("name").first()
    return None


def control_plan_for_scope_qs(
    *,
    church=None,
    year=None,
    level="CHURCH",
    district=None,
    conference=None,
):
    return (
        plans_for_scope_qs(
            church=church,
            year=year,
            level=level,
            district=district,
            conference=conference,
        )
        .filter(status__in=BudgetPlan.CONTROL_STATUSES)
        .order_by("-revision")
    )


def budgets_for_plan_qs(plan):
    if not plan:
        return Budget.objects.none()
    return budgets_base_qs().filter(plan=plan).order_by("account__name", "department__name")


def budgets_for_scope_qs(
    *,
    church=None,
    year=None,
    level="CHURCH",
    district=None,
    conference=None,
    plan=None,
    adopted_only=False,
):
    if plan is not None:
        return budgets_for_plan_qs(plan)
    qs = budgets_base_qs()
    if year:
        qs = qs.filter(year=year)
    if level:
        qs = qs.filter(level=level)
    if level in {"CHURCH", "DEPARTMENT"} and church:
        qs = qs.filter(church=church)
    elif level == "DISTRICT" and district:
        qs = qs.filter(district=district)
    elif level == "CONFERENCE" and conference:
        qs = qs.filter(conference=conference)
    if adopted_only:
        control = control_plan_for_scope_qs(
            church=church,
            year=year,
            level=level,
            district=district,
            conference=conference,
        ).first()
        if not control:
            return Budget.objects.none()
        qs = qs.filter(plan=control)
    return qs.order_by("account__name", "department__name")


def church_budget_line_for_account_year(church, account, year, *, level="CHURCH"):
    plan = (
        plans_for_scope_qs(church=church, year=year, level=level)
        .filter(status__in=BudgetPlan.CONTROL_STATUSES)
        .order_by("-revision")
        .first()
    )
    if not plan:
        return None
    return Budget.objects.filter(plan=plan, account=account).first()


def budget_by_pk(pk):
    return budgets_base_qs().filter(pk=pk).first()


def churches_for_budget_qs(budget):
    if budget.level == "CHURCH":
        return Church.objects.filter(pk=budget.church_id)
    if budget.level == "DEPARTMENT":
        return Church.objects.filter(pk=budget.church_id)
    if budget.level == "DISTRICT" and budget.district_id:
        return Church.objects.filter(district_id=budget.district_id)
    if budget.level == "CONFERENCE" and budget.conference_id:
        return Church.objects.filter(district__zone__conference_id=budget.conference_id)
    return Church.objects.none()


def account_actual_for_year(churches_qs, account, year):
    """Sum approved transaction lines for an account across churches in a year."""
    actual = TransactionLine.objects.filter(
        account=account,
        transaction__church__in=churches_qs,
        transaction__approval_status="APPROVED",
        transaction__is_voided=False,
        transaction__date__year=year,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    return abs(actual)


def account_actuals_rolling_weeks(churches_qs, account_ids, *, weeks=13, as_of=None):
    """Approved line totals per account over the last N weeks (abs amounts)."""
    if not account_ids:
        return {}
    as_of = as_of or timezone.localdate()
    start = as_of - timedelta(weeks=weeks)
    unique_ids = list({a for a in account_ids})
    totals = (
        TransactionLine.objects.filter(
            account_id__in=unique_ids,
            transaction__church__in=churches_qs,
            transaction__approval_status="APPROVED",
            transaction__is_voided=False,
            transaction__date__gte=start,
            transaction__date__lte=as_of,
        )
        .values("account_id")
        .annotate(total=Sum("amount"))
    )
    out = {aid: Decimal("0.00") for aid in unique_ids}
    for row in totals:
        out[row["account_id"]] = abs(row["total"] or Decimal("0.00"))
    return out


def account_actuals_for_year(churches_qs, account_ids, year):
    """Bulk actuals keyed by account id for approved lines in a calendar year."""
    if not account_ids:
        return {}
    unique_ids = list({a for a in account_ids})
    totals = (
        TransactionLine.objects.filter(
            account_id__in=unique_ids,
            transaction__church__in=churches_qs,
            transaction__approval_status="APPROVED",
            transaction__is_voided=False,
            transaction__date__year=year,
        )
        .values("account_id")
        .annotate(total=Sum("amount"))
    )
    out = {aid: Decimal("0.00") for aid in unique_ids}
    for row in totals:
        out[row["account_id"]] = abs(row["total"] or Decimal("0.00"))
    return out


def duplicate_budget_qs(budget):
    if not budget.plan_id:
        return Budget.objects.none()
    qs = Budget.objects.filter(plan_id=budget.plan_id, account=budget.account)
    if budget.pk:
        qs = qs.exclude(pk=budget.pk)
    if budget.level == "CHURCH":
        return qs.filter(department__isnull=True)
    if budget.level == "DEPARTMENT":
        return qs.filter(department=budget.department)
    return qs


def duplicate_budget_exists(budget):
    return duplicate_budget_qs(budget).exists()


def accounts_for_church_qs(church):
    if not church:
        return Account.objects.none()
    return Account.objects.filter(church=church).order_by("name")


def departments_for_church_qs(church):
    if not church:
        return Department.objects.none()
    return Department.objects.filter(church=church).order_by("name")


def submitted_plans_for_user_qs(user):
    """Submitted budget plans this user may approve (scoped to manageable churches)."""
    if not user or not user.is_active or not can_approve_budgets(user):
        return BudgetPlan.objects.none()
    manageable = get_manageable_churches(user)
    if not manageable.exists():
        return BudgetPlan.objects.none()
    church_ids = list(manageable.values_list("pk", flat=True))
    district_ids = list(manageable.values_list("district_id", flat=True).distinct())
    conference_ids = list(
        manageable.values_list("district__zone__conference_id", flat=True).distinct()
    )
    scope_q = Q(level__in=("CHURCH", "DEPARTMENT"), church_id__in=church_ids)
    scope_q |= Q(level="DISTRICT", district_id__in=district_ids)
    scope_q |= Q(level="CONFERENCE", conference_id__in=conference_ids)
    return (
        BudgetPlan.objects.filter(status=BudgetPlan.STATUS_SUBMITTED)
        .filter(scope_q)
        .select_related("church", "district", "conference", "submitted_by")
        .order_by("-submitted_at", "-year")
    )


def submitted_plans_count_for_user(user) -> int:
    return submitted_plans_for_user_qs(user).count()
