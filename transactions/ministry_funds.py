"""Designated offering / ministry fund balances (GL net on income accounts)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from transactions.finance_display import credit_normal_net_display
from transactions.models import Account, TransactionLine

# Matches ledger EXTENDED_ACCOUNTS ministry pots (excludes General Income).
MINISTRY_FUND_ACCOUNT_NAMES = (
    "Thanksgiving Offering",
    "Building Fund",
    "Mission Offering",
    "Special Project Income",
    "Youth Offering",
    "Sabbath School Offering",
    "Women's Ministries Offering",
    "Pledge Income",
    "Welfare Fund",
)

_MINISTRY_ACCOUNT_TYPES = frozenset({"INCOME", "WELFARE_FUND"})


def ministry_fund_accounts(church):
    return Account.objects.filter(
        church=church,
        is_active=True,
        name__in=MINISTRY_FUND_ACCOUNT_NAMES,
        account_type__in=_MINISTRY_ACCOUNT_TYPES,
    ).order_by("name")


def account_net_activity(
    church,
    account,
    *,
    end_date: date | None = None,
    start_date: date | None = None,
) -> Decimal:
    """
    Net designated-fund activity through end_date (credit-normal display).

    Receipts minus ministry spend posted to the same account.
    """
    end_date = end_date or timezone.localdate()
    qs = TransactionLine.objects.filter(
        account=account,
        transaction__church=church,
        transaction__approval_status="APPROVED",
        transaction__is_voided=False,
        transaction__date__lte=end_date,
    )
    if start_date:
        qs = qs.filter(transaction__date__gte=start_date)
    signed = qs.aggregate(t=Sum("amount"))["t"] or Decimal("0")
    return credit_normal_net_display(signed)


def ministry_fund_balances(
    church,
    *,
    end_date: date | None = None,
    start_date: date | None = None,
    include_zero: bool = False,
):
    """
    List ministry fund rows for dashboards.

    Each row: account_id, name, account_type, balance, has_activity.
    """
    end_date = end_date or timezone.localdate()
    rows = []
    for account in ministry_fund_accounts(church):
        balance = account_net_activity(
            church, account, end_date=end_date, start_date=start_date
        )
        has_activity = TransactionLine.objects.filter(
            account=account,
            transaction__church=church,
            transaction__approval_status="APPROVED",
            transaction__is_voided=False,
            transaction__date__lte=end_date,
        ).exists()
        if not include_zero and not has_activity and balance == 0:
            continue
        rows.append(
            {
                "account_id": str(account.pk),
                "name": account.name,
                "account_type": account.account_type,
                "balance": balance,
                "has_activity": has_activity,
            }
        )
    rows.sort(key=lambda r: (-r["balance"], r["name"]))
    return rows