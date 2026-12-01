"""In-app notifications for budget plan submit / approve / reject."""

from __future__ import annotations

from django.db.models import Q
from django.urls import reverse

from accounts.models import User
from dashboard.models import Notification
from dashboard.services import notify_user, notify_users
from permissions.checks import can_approve_budgets
from permissions.scoping import get_manageable_churches
from transactions.models import BudgetPlan


def _plan_scope_label(plan: BudgetPlan) -> str:
    if plan.church_id:
        return plan.church.name
    if plan.district_id:
        return f"District: {plan.district.name}"
    if plan.conference_id:
        return f"Conference: {plan.conference.name}"
    return "Budget"


def plan_review_url(plan: BudgetPlan) -> str:
    return f"{reverse('budgets:list')}?year={plan.year}&level={plan.level}"


def churches_for_plan_qs(plan: BudgetPlan):
    from organization.models import Church

    if plan.level in {"CHURCH", "DEPARTMENT"} and plan.church_id:
        return Church.objects.filter(pk=plan.church_id)
    if plan.level == "DISTRICT" and plan.district_id:
        return Church.objects.filter(district_id=plan.district_id, is_active=True)
    if plan.level == "CONFERENCE" and plan.conference_id:
        return Church.objects.filter(
            district__zone__conference_id=plan.conference_id,
            is_active=True,
        )
    return Church.objects.none()


def approvers_for_plan(plan: BudgetPlan, *, exclude_user=None):
    """Staff who may approve this plan (maker–checker: submitter excluded)."""
    if plan is None or plan.status != BudgetPlan.STATUS_SUBMITTED:
        return []
    exclude_id = getattr(exclude_user, "pk", None)
    church_ids = list(churches_for_plan_qs(plan).values_list("pk", flat=True)[:200])
    if not church_ids:
        return []
    qs = User.objects.filter(is_active=True, is_platform_user=False)
    district_ids = list(
        churches_for_plan_qs(plan).values_list("district_id", flat=True).distinct()
    )
    qs = qs.filter(
        Q(church_id__in=church_ids)
        | Q(scope_district_id__in=district_ids)
        | Q(church__district_id__in=district_ids)
    )
    manageable = None
    recipients = []
    seen = set()
    for user in qs.distinct():
        if exclude_id and user.pk == exclude_id:
            continue
        if not can_approve_budgets(user):
            continue
        if manageable is None:
            manageable = get_manageable_churches(user)
        if not manageable.filter(pk__in=church_ids).exists():
            continue
        if user.pk in seen:
            continue
        seen.add(user.pk)
        recipients.append(user)
    return recipients


def clear_budget_pending_notifications(plan: BudgetPlan):
    key = f"budget.pending.{plan.pk}"
    Notification.objects.filter(event_key=key, read=False).update(read=True)


def notify_budget_pending(plan: BudgetPlan):
    if plan is None or plan.status != BudgetPlan.STATUS_SUBMITTED:
        return []
    recipients = approvers_for_plan(plan, exclude_user=plan.submitted_by)
    if not recipients:
        return []
    scope = _plan_scope_label(plan)
    level = plan.get_level_display()
    url = plan_review_url(plan)
    notify_users(
        recipients,
        f"Budget awaiting approval — {plan.year} {level}",
        f"{scope}: annual budget was submitted and needs your review.",
        category="FINANCE",
        action_url=url,
        severity="WARNING",
        event_key=f"budget.pending.{plan.pk}",
    )
    return recipients


def notify_budget_outcome(plan: BudgetPlan, *, approved: bool, actor=None, reason: str = ""):
    maker = getattr(plan, "submitted_by", None)
    if not maker or not maker.is_active:
        return None
    actor_id = getattr(actor, "pk", None)
    if actor_id and maker.pk == actor_id:
        return None
    clear_budget_pending_notifications(plan)
    verb = "approved" if approved else "rejected"
    scope = _plan_scope_label(plan)
    level = plan.get_level_display()
    url = plan_review_url(plan) if approved else ""
    message = f"{scope} — {plan.year} {level} budget was {verb}."
    if reason and not approved:
        message = f"{message} Reason: {reason}"
    return notify_user(
        maker,
        f"Budget {verb}",
        message,
        category="FINANCE",
        action_url=url,
        severity="INFO" if approved else "WARNING",
        event_key=f"budget.{verb}.{plan.pk}",
    )