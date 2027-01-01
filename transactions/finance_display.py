"""Map signed GL line sums to income-statement / dashboard display amounts."""

from __future__ import annotations

from decimal import Decimal

# Operating receipts: tithe, combined, and other income. Combined Retention is a
# restricted fund, matching the Balance Sheet, and is excluded from surplus.
OPERATING_RECEIPT_TYPES = frozenset({"TITHE", "COMBINED", "INCOME"})
FUND_RECEIPT_TYPES = frozenset({"WELFARE_FUND", "COMBINED_RETENTION"})
EXPENSE_TYPES = frozenset(
    {"EXPENSE", "SALARY_EXPENSE", "EMPLOYER_SSNIT_EXPENSE", "DEPRECIATION_EXPENSE"}
)
# Member giving rollups (credit-normal); includes remit split lines.
GIVING_CREDIT_NORMAL_TYPES = frozenset(
    {
        "TITHE",
        "TITHE_REMIT_PAYABLE",
        "COMBINED",
        "COMBINED_RETENTION",
        "COMBINED_REMIT_PAYABLE",
        "INCOME",
        "WELFARE_FUND",
    }
)

_CREDIT_NORMAL_TYPES = OPERATING_RECEIPT_TYPES | FUND_RECEIPT_TYPES | GIVING_CREDIT_NORMAL_TYPES


def period_activity_display(account_type: str, signed_total) -> Decimal:
    """
    Convert a signed Sum(amount) bucket to activity for reports and charts.

    Line amounts are debit-positive. Credit-normal receipts negate net so credits
    increase income and debits (e.g. adjustments) reduce it.
    """
    if signed_total is None:
        return Decimal("0")
    signed_total = Decimal(str(signed_total))
    if account_type in _CREDIT_NORMAL_TYPES:
        return -signed_total
    if account_type in EXPENSE_TYPES:
        return signed_total
    return abs(signed_total)


def credit_normal_net_display(signed_total) -> Decimal:
    """Net activity magnitude for credit-normal accounts (no account type context)."""
    return period_activity_display("INCOME", signed_total)