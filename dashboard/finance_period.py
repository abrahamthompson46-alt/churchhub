"""Business-month anchors for dashboard finance KPIs (working day, not wall clock)."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Iterable

from django.utils import timezone

if TYPE_CHECKING:
    from organization.models import Church


def church_finance_as_of(church) -> date:
    """Posting month anchor: open working day, else last closed day, else today."""
    from transactions.services import get_working_day_status

    status = get_working_day_status(church)
    if status.get("working_date"):
        return status["working_date"]
    last = status.get("last_closed")
    if last is not None:
        return last.date
    return timezone.localdate()


def finance_as_of_for_churches(churches: Iterable[Church]) -> date:
    """Single anchor when all churches share a business month; else wall-clock today (charts only)."""
    months = {church_finance_as_of(c).replace(day=1) for c in churches}
    if len(months) == 1:
        return church_finance_as_of(next(iter(churches)))
    return timezone.localdate()


def finance_period_label_for_churches(churches: Iterable[Church]) -> tuple[str, date | None]:
    """
    Human label for KPI cards and optional unified month_start for drill-down links.

    When congregations use different open business months, totals are still per-church
    business month but drill-down links omit a single date range.
    """
    church_list = list(churches)
    if not church_list:
        today = timezone.localdate()
        return today.strftime("%B %Y"), today.replace(day=1)
    month_starts = {church_finance_as_of(c).replace(day=1) for c in church_list}
    if len(month_starts) == 1:
        month_start = month_starts.pop()
        return month_start.strftime("%B %Y"), month_start
    return "Mixed business months", None