"""Helpers for tests that create budget lines."""

from transactions.models import Budget, BudgetPlan


def plan_for_scope(
    *,
    church=None,
    district=None,
    conference=None,
    year,
    level="CHURCH",
    status=BudgetPlan.STATUS_APPROVED,
):
    lookup = {"year": year, "level": level, "revision": 1}
    defaults = {
        "status": status,
        "district_id": district.pk if district else None,
        "conference_id": conference.pk if conference else None,
        "notes": "Test plan",
    }
    if level in {"CHURCH", "DEPARTMENT"}:
        lookup["church"] = church
        defaults["church"] = church
    elif level == "DISTRICT":
        lookup["district"] = district
    elif level == "CONFERENCE":
        lookup["conference"] = conference

    plan, _ = BudgetPlan.objects.get_or_create(**lookup, defaults=defaults)
    if plan.status != status:
        plan.status = status
        plan.save(update_fields=["status"])
    return plan


def approved_plan_for_scope(**kwargs):
    return plan_for_scope(status=BudgetPlan.STATUS_APPROVED, **kwargs)


def draft_plan_for_scope(**kwargs):
    return plan_for_scope(status=BudgetPlan.STATUS_DRAFT, **kwargs)


def create_budget_line(**kwargs):
    plan_status = kwargs.pop("plan_status", BudgetPlan.STATUS_APPROVED)
    plan = kwargs.pop("plan", None)
    if plan is None:
        church = kwargs.get("church")
        year = kwargs.get("year")
        level = kwargs.get("level", "CHURCH")
        plan = plan_for_scope(
            church=church,
            district=kwargs.get("district"),
            conference=kwargs.get("conference"),
            year=year,
            level=level,
            status=plan_status,
        )
    return Budget.objects.create(plan=plan, **kwargs)