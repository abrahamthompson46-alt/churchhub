"""Budget plan adoption workflow (draft → submitted → approved → locked)."""

from __future__ import annotations

from django.db import transaction as db_transaction
from django.utils import timezone

from budgets import repositories as repo
from budgets import selectors
from budgets.services import BudgetServiceError, log_budget_audit
from permissions.checks import can_approve_budgets, can_lock_budgets
from transactions.models import Budget, BudgetPlan


class BudgetWorkflowError(BudgetServiceError):
    pass


def _plan_qs(*, level, year, church=None, district=None, conference=None):
    return selectors.plans_for_scope_qs(
        level=level,
        year=year,
        church=church,
        district=district,
        conference=conference,
    )


def control_plan_for_scope(*, level, year, church=None, district=None, conference=None):
    """Approved or locked plan that drives variance and posting warnings."""
    return (
        _plan_qs(
            level=level,
            year=year,
            church=church,
            district=district,
            conference=conference,
        )
        .filter(status__in=BudgetPlan.CONTROL_STATUSES)
        .order_by("-revision")
        .first()
    )


def working_plan_for_scope(*, level, year, church=None, district=None, conference=None):
    """Draft or submitted plan in progress; otherwise active control plan."""
    draft = (
        _plan_qs(level=level, year=year, church=church, district=district, conference=conference)
        .filter(status__in=(BudgetPlan.STATUS_DRAFT, BudgetPlan.STATUS_SUBMITTED))
        .order_by("-revision")
        .first()
    )
    if draft:
        return draft
    return control_plan_for_scope(
        level=level,
        year=year,
        church=church,
        district=district,
        conference=conference,
    )


def ensure_draft_plan(*, level, year, church, user, district=None, conference=None):
    """Return editable DRAFT plan, creating an empty one or raising if submitted."""
    existing_draft = (
        _plan_qs(
            level=level,
            year=year,
            church=church,
            district=district,
            conference=conference,
        )
        .filter(status=BudgetPlan.STATUS_DRAFT)
        .order_by("-revision")
        .first()
    )
    if existing_draft:
        return existing_draft

    submitted = (
        _plan_qs(
            level=level,
            year=year,
            church=church,
            district=district,
            conference=conference,
        )
        .filter(status=BudgetPlan.STATUS_SUBMITTED)
        .exists()
    )
    if submitted:
        raise BudgetWorkflowError(
            "A budget is awaiting approval. Recall is not supported — wait for approve/reject."
        )

    control = control_plan_for_scope(
        level=level,
        year=year,
        church=church,
        district=district,
        conference=conference,
    )
    if control:
        raise BudgetWorkflowError(
            "The adopted budget is locked in. Open an amendment before adding or editing lines."
        )

    plan = BudgetPlan(
        level=level,
        year=int(year),
        church=church if level in {"CHURCH", "DEPARTMENT"} else None,
        district=district if level == "DISTRICT" else None,
        conference=conference if level == "CONFERENCE" else None,
        status=BudgetPlan.STATUS_DRAFT,
        revision=1,
    )
    if level in {"CHURCH", "DEPARTMENT"}:
        plan.church = church
    elif level == "DISTRICT":
        plan.district = district or (church.district if church else None)
    elif level == "CONFERENCE" and conference:
        plan.conference = conference
    elif level == "CONFERENCE" and church:
        plan.conference = church.district.zone.conference

    repo.save_plan(plan)
    if church:
        log_budget_audit(church, "BUDGET_AMEND", user, budget=None, details={"plan_id": str(plan.pk), "event": "create_draft"})
    return plan


@db_transaction.atomic
def open_amendment(*, level, year, church, user, district=None, conference=None):
    """Copy the active control plan into a new DRAFT revision."""
    if not can_lock_budgets(user) and not can_approve_budgets(user):
        # manage_budgets callers use this path
        pass
    control = control_plan_for_scope(
        level=level,
        year=year,
        church=church,
        district=district,
        conference=conference,
    )
    if not control:
        return ensure_draft_plan(
            level=level,
            year=year,
            church=church,
            user=user,
            district=district,
            conference=conference,
        )
    if control.status == BudgetPlan.STATUS_LOCKED:
        raise BudgetWorkflowError("Unlock the budget year before amending.")

    if (
        _plan_qs(level=level, year=year, church=church, district=district, conference=conference)
        .filter(status__in=(BudgetPlan.STATUS_DRAFT, BudgetPlan.STATUS_SUBMITTED))
        .exists()
    ):
        raise BudgetWorkflowError("A draft or submitted revision already exists.")

    plan = BudgetPlan(
        level=level,
        year=int(year),
        status=BudgetPlan.STATUS_DRAFT,
        revision=control.revision + 1,
        notes=f"Amendment from revision {control.revision}",
    )
    if level in {"CHURCH", "DEPARTMENT"}:
        plan.church = church
    elif level == "DISTRICT":
        plan.district = district or church.district
    elif level == "CONFERENCE":
        plan.conference = conference or church.district.zone.conference
    repo.save_plan(plan)

    for line in control.lines.all():
        Budget.objects.create(
            plan=plan,
            level=line.level,
            year=line.year,
            church=line.church,
            district=line.district,
            conference=line.conference,
            department=line.department,
            account=line.account,
            amount=line.amount,
            notes=line.notes,
        )

    log_budget_audit(
        church,
        "BUDGET_AMEND",
        user,
        budget=None,
        details={"plan_id": str(plan.pk), "from_revision": control.revision},
    )
    return plan


def assert_plan_editable(plan):
    if plan.status != BudgetPlan.STATUS_DRAFT:
        raise BudgetWorkflowError("Only draft budgets can be edited.")


def _audit_church(plan):
    return plan.church or selectors.church_for_plan_audit(plan)


def _count_lines(plan):
    return plan.lines.count()


@db_transaction.atomic
def submit_plan(plan, user):
    assert_plan_editable(plan)
    if _count_lines(plan) < 1:
        raise BudgetWorkflowError("Add at least one budget line before submitting.")
    plan.status = BudgetPlan.STATUS_SUBMITTED
    plan.submitted_at = timezone.now()
    plan.submitted_by = user
    plan.rejected_at = None
    plan.rejected_by = None
    plan.rejection_reason = ""
    repo.save_plan(
        plan,
        update_fields=[
            "status",
            "submitted_at",
            "submitted_by",
            "rejected_at",
            "rejected_by",
            "rejection_reason",
            "updated_at",
        ],
    )
    church = _audit_church(plan)
    log_budget_audit(church, "BUDGET_SUBMIT", user, budget=None, details={"plan_id": str(plan.pk)})
    from budgets.notifications import notify_budget_pending

    notify_budget_pending(plan)


@db_transaction.atomic
def approve_plan(plan, user):
    if not can_approve_budgets(user):
        raise BudgetWorkflowError("You do not have permission to approve budgets.")
    if plan.status != BudgetPlan.STATUS_SUBMITTED:
        raise BudgetWorkflowError("Only submitted budgets can be approved.")
    if plan.submitted_by_id and plan.submitted_by_id == user.pk:
        raise BudgetWorkflowError("The submitter cannot approve the same budget (maker–checker).")

    _plan_qs(
        level=plan.level,
        year=plan.year,
        church=plan.church,
        district=plan.district,
        conference=plan.conference,
    ).filter(status=BudgetPlan.STATUS_APPROVED).update(status=BudgetPlan.STATUS_SUPERSEDED)

    plan.status = BudgetPlan.STATUS_APPROVED
    plan.approved_at = timezone.now()
    plan.approved_by = user
    repo.save_plan(
        plan,
        update_fields=["status", "approved_at", "approved_by", "updated_at"],
    )
    church = _audit_church(plan)
    log_budget_audit(church, "BUDGET_APPROVE", user, budget=None, details={"plan_id": str(plan.pk)})
    from budgets.notifications import notify_budget_outcome

    notify_budget_outcome(plan, approved=True, actor=user)


@db_transaction.atomic
def reject_plan(plan, user, reason):
    if not can_approve_budgets(user):
        raise BudgetWorkflowError("You do not have permission to reject budgets.")
    if plan.status != BudgetPlan.STATUS_SUBMITTED:
        raise BudgetWorkflowError("Only submitted budgets can be rejected.")
    reason = (reason or "").strip()
    if not reason:
        raise BudgetWorkflowError("A rejection reason is required.")
    plan.status = BudgetPlan.STATUS_DRAFT
    plan.rejected_at = timezone.now()
    plan.rejected_by = user
    plan.rejection_reason = reason[:500]
    repo.save_plan(
        plan,
        update_fields=[
            "status",
            "rejected_at",
            "rejected_by",
            "rejection_reason",
            "updated_at",
        ],
    )
    church = _audit_church(plan)
    log_budget_audit(
        church,
        "BUDGET_REJECT",
        user,
        budget=None,
        details={"plan_id": str(plan.pk), "reason": reason[:500]},
    )
    from budgets.notifications import notify_budget_outcome

    notify_budget_outcome(plan, approved=False, actor=user, reason=reason)


@db_transaction.atomic
def lock_plan(plan, user):
    if not can_lock_budgets(user):
        raise BudgetWorkflowError("You do not have permission to lock budgets.")
    if plan.status != BudgetPlan.STATUS_APPROVED:
        raise BudgetWorkflowError("Only approved budgets can be locked.")
    plan.status = BudgetPlan.STATUS_LOCKED
    plan.locked_at = timezone.now()
    plan.locked_by = user
    repo.save_plan(plan, update_fields=["status", "locked_at", "locked_by", "updated_at"])
    church = _audit_church(plan)
    log_budget_audit(church, "BUDGET_LOCK", user, budget=None, details={"plan_id": str(plan.pk)})


@db_transaction.atomic
def unlock_plan(plan, user, reason=""):
    if not can_lock_budgets(user):
        raise BudgetWorkflowError("You do not have permission to unlock budgets.")
    if plan.status != BudgetPlan.STATUS_LOCKED:
        raise BudgetWorkflowError("Only locked budgets can be unlocked.")
    plan.status = BudgetPlan.STATUS_APPROVED
    plan.locked_at = None
    plan.locked_by = None
    repo.save_plan(
        plan,
        update_fields=["status", "locked_at", "locked_by", "updated_at"],
    )
    church = _audit_church(plan)
    log_budget_audit(
        church,
        "BUDGET_UNLOCK",
        user,
        budget=None,
        details={"plan_id": str(plan.pk), "reason": (reason or "")[:500]},
    )


def get_plan_for_user(pk, user, church):
    """Load plan within scope; church may be context anchor for district/conf."""
    plan = selectors.plan_by_pk(pk)
    if not plan:
        raise BudgetWorkflowError("Budget plan not found.")
    if plan.level in {"CHURCH", "DEPARTMENT"}:
        if not church or plan.church_id != church.pk:
            raise BudgetWorkflowError("Budget plan not in your church scope.")
    elif plan.level == "DISTRICT":
        if not church or plan.district_id != church.district_id:
            raise BudgetWorkflowError("Budget plan not in your district scope.")
    elif plan.level == "CONFERENCE":
        if not church:
            raise BudgetWorkflowError("Select a church context.")
        if plan.conference_id != church.district.zone.conference_id:
            raise BudgetWorkflowError("Budget plan not in your conference scope.")
    return plan