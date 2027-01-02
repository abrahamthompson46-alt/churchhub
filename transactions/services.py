"""
Financial services — balanced double-entry posting and audit trail.
"""

from datetime import date
import logging

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction as db_transaction
from django.db.models import Sum
from django.utils import timezone

from permissions.superadmin import is_superadmin

from . import repositories as repo
from . import selectors
from .models import (
    Account,
    BankReconciliation,
    BankReconciliationItem,
    FinancialAuditLog,
    FinancialPeriod,
    MonthlyCutoff,
    Transaction,
    TransactionLine,
    TreasuryApprovalPolicy,
    WorkingDay,
)


class UnbalancedTransactionError(ValueError):
    pass


class PeriodLockedError(ValueError):
    pass


class WorkingDayClosedError(ValueError):
    pass


logger = logging.getLogger(__name__)


def _log_audit(church, action, user, transaction=None, details=None):
    result = repo.create_audit_log(
        church=church,
        action=action,
        user=user,
        transaction=transaction,
        details=details,
    )
    if transaction is not None and action in {"CREATE", "APPROVE", "VOID"}:
        try:
            from intelligence.services import evaluate_transaction

            evaluate_transaction(transaction)
        except Exception:
            logger.exception("Intelligence evaluation failed after %s", action)
    return result


def _quantize_currency(amount):
    from church_system.money import quantize_money

    return quantize_money(amount)


def validate_transaction_balance(transaction):
    """Raise if journal lines do not sum to zero (within one cent tolerance)."""
    total = repo.transaction_line_sum(transaction)
    if _quantize_currency(total) != Decimal("0.00"):
        raise UnbalancedTransactionError(
            f"Transaction {transaction.reference} is unbalanced: sum={total}"
        )
    return True


def assert_period_open(church, transaction_date=None):
    """Raise if the church's financial period for the given date is locked."""
    transaction_date = transaction_date or timezone.now().date()
    if selectors.is_financial_period_locked(
        church, transaction_date.year, transaction_date.month
    ):
        raise PeriodLockedError(
            f"Financial period {transaction_date.strftime('%B %Y')} is locked for {church.name}."
        )


def get_active_working_day(church):
    """Return the currently open working day for a church, if any."""
    return selectors.active_working_day(church)


def get_working_day_status(church):
    """Summary for templates: system clock vs business day."""
    active = get_active_working_day(church)
    system_date = timezone.localdate()
    return {
        "system_date": system_date,
        "active_working_day": active,
        "working_date": active.date if active else None,
        "is_open": bool(active),
        "last_closed": selectors.last_closed_working_day(church),
    }


def resolve_transaction_date(church, date=None):
    """Default posting date: explicit date, else open working day, else today."""
    if date:
        return date
    active = get_active_working_day(church)
    if active:
        return active.date
    return timezone.localdate()


def assert_working_day_allows_posting(church, transaction_date):
    """Require an open working day and matching business date for financial posts."""
    active = get_active_working_day(church)
    if not active:
        raise WorkingDayClosedError(
            f"No working day is open for {church.name}. Open the day before recording transactions."
        )
    if transaction_date != active.date:
        raise WorkingDayClosedError(
            f"Transactions must be posted to the open working day ({active.date:%d %b %Y}). "
            f"Received {transaction_date:%d %b %Y}."
        )
    if active.status != WorkingDay.STATUS_OPEN:
        raise WorkingDayClosedError(f"Working day {active.date:%d %b %Y} is closed.")


@db_transaction.atomic
def open_working_day(church, business_date, user, notes=""):
    """Open a business day for financial posting."""
    business_date = business_date or timezone.localdate()
    assert_period_open(church, business_date)

    current_open = get_active_working_day(church)
    if current_open and current_open.date != business_date:
        raise ValueError(
            f"Close the open working day ({current_open.date:%d %b %Y}) before opening another."
        )

    existing = selectors.working_day_for_date(church, business_date)
    if existing and existing.status == WorkingDay.STATUS_OPEN:
        raise ValueError(f"Working day {business_date:%d %b %Y} is already open.")

    if existing and existing.status == WorkingDay.STATUS_CLOSED:
        existing.status = WorkingDay.STATUS_OPEN
        existing.opened_by = user
        existing.opened_at = timezone.now()
        existing.closed_at = None
        existing.closed_by = None
        existing.notes = notes or existing.notes
        working_day = repo.save_working_day(existing)
    else:
        working_day = repo.create_working_day(
            church=church,
            date=business_date,
            status=WorkingDay.STATUS_OPEN,
            opened_by=user,
            notes=notes,
        )

    _log_audit(
        church,
        "UPDATE",
        user,
        details={"action": "open_working_day", "date": business_date.isoformat()},
    )
    return working_day


@db_transaction.atomic
def close_working_day(church, user, notes=""):
    """Close the currently open working day."""
    active = get_active_working_day(church)
    if not active:
        raise ValueError("No working day is currently open.")

    active.status = WorkingDay.STATUS_CLOSED
    active.closed_at = timezone.now()
    active.closed_by = user
    if notes:
        active.notes = notes
    repo.save_working_day(
        active,
        update_fields=["status", "closed_at", "closed_by", "notes", "updated_at"],
    )

    _log_audit(
        church,
        "UPDATE",
        user,
        details={"action": "close_working_day", "date": active.date.isoformat()},
    )
    return active


def get_recent_working_days(church, limit=10):
    return selectors.recent_working_days(church, limit=limit)


def lock_financial_period(church, year, month, user, notes=""):
    """Lock a month to prevent new or modified transactions."""
    period, _ = FinancialPeriod.objects.update_or_create(
        church=church,
        year=year,
        month=month,
        defaults={"is_locked": True, "locked_at": timezone.now(), "locked_by": user, "notes": notes},
    )
    if not period.is_locked:
        period.is_locked = True
        period.locked_at = timezone.now()
        period.locked_by = user
        period.notes = notes
        period.save()
    _log_audit(church, "UPDATE", user, details={"action": "lock_period", "year": year, "month": month})
    return period


def unlock_financial_period(church, year, month, user, notes=""):
    """Unlock a month to allow new transactions."""
    period = FinancialPeriod.objects.filter(church=church, year=year, month=month).first()
    if not period or not period.is_locked:
        raise ValueError("Period is not locked.")
    period.is_locked = False
    period.notes = notes or period.notes
    period.save(update_fields=["is_locked", "notes"])
    _log_audit(church, "UPDATE", user, details={"action": "unlock_period", "year": year, "month": month})
    return period


def get_financial_periods(church, year=None):
    """Return period lock status for each month in a year."""
    year = year or timezone.now().year
    periods = {
        p.month: p
        for p in selectors.financial_periods_for_year(church, year)
    }
    return [
        {
            "year": year,
            "month": m,
            "label": date(year, m, 1).strftime("%B"),
            "period": periods.get(m),
            "is_locked": periods[m].is_locked if m in periods else False,
        }
        for m in range(1, 13)
    ]


CORE_ACCOUNT_NAMES = {
    "TITHE": "Tithe",
    "COMBINED": "Combined Offering",
    "INCOME": "General Income",
    "EXPENSE": "General Expense",
    "DISTRICT_PAYABLE": "District Payable",
    "TITHE_REMIT_PAYABLE": "Tithe Remittance Payable",
    "COMBINED_REMIT_PAYABLE": "Combined Remittance Payable",
    "COMBINED_RETENTION": "Combined Retention Income",
    "WELFARE_FUND": "Welfare Fund",
    "REMITTANCE_RECEIVABLE": "Remittance Receivable",
    "SALARY_EXPENSE": "Salaries & Allowances",
    "EMPLOYER_SSNIT_EXPENSE": "Employer SSNIT Expense",
    "SALARIES_PAYABLE": "Salaries Payable",
    "PAYE_PAYABLE": "PAYE Payable",
    "SSNIT_PAYABLE": "SSNIT Payable",
    "PENSION_PAYABLE": "Pension Payable",
    "BANK": "Main Bank",
    "CASH": "Cash",
    "FIXED_ASSET": "Property, Plant & Equipment",
    "ACCUMULATED_DEPRECIATION": "Accumulated Depreciation",
    "DEPRECIATION_EXPENSE": "Depreciation Expense",
}


def _get_account(church, account_type):
    name = CORE_ACCOUNT_NAMES.get(account_type)
    if not name:
        raise ValueError(f"Unknown account type: {account_type}")
    return repo.get_account_by_name(church, name)


def _post_line(transaction, account, amount, fund=""):
    if account.church_id != transaction.church_id:
        raise ValueError(
            f"Account {account.name} does not belong to church {transaction.church.name}."
        )
    return repo.create_transaction_line(
        transaction=transaction,
        account=account,
        amount=amount,
        fund=fund,
    )


# ==========================================
# DEFAULT ACCOUNT CREATION
# ==========================================

def create_default_accounts(church):
    from transactions.account_codes import ACCOUNT_CODE_BY_NAME

    defaults = [
        ("Tithe", "TITHE"),
        ("Combined Offering", "COMBINED"),
        ("General Income", "INCOME"),
        ("General Expense", "EXPENSE"),
        ("District Payable", "DISTRICT_PAYABLE"),
        ("Tithe Remittance Payable", "TITHE_REMIT_PAYABLE"),
        ("Combined Remittance Payable", "COMBINED_REMIT_PAYABLE"),
        ("Combined Retention Income", "COMBINED_RETENTION"),
        ("Welfare Fund", "WELFARE_FUND"),
        ("Remittance Receivable", "REMITTANCE_RECEIVABLE"),
        ("Salaries & Allowances", "SALARY_EXPENSE"),
        ("Employer SSNIT Expense", "EMPLOYER_SSNIT_EXPENSE"),
        ("Salaries Payable", "SALARIES_PAYABLE"),
        ("PAYE Payable", "PAYE_PAYABLE"),
        ("SSNIT Payable", "SSNIT_PAYABLE"),
        ("Pension Payable", "PENSION_PAYABLE"),
        ("Main Bank", "BANK"),
        ("Cash", "CASH"),
        ("Property, Plant & Equipment", "FIXED_ASSET"),
        ("Accumulated Depreciation", "ACCUMULATED_DEPRECIATION"),
        ("Depreciation Expense", "DEPRECIATION_EXPENSE"),
    ]

    for name, acc_type in defaults:
        code = ACCOUNT_CODE_BY_NAME.get(name, "")
        Account.objects.update_or_create(
            church=church,
            name=name,
            defaults={"account_type": acc_type, "code": code, "is_active": True},
        )


def create_default_offering_categories(church):
    """Seed standard offering categories linked to church accounts."""
    from transactions.account_codes import code_for_name

    from .models import OfferingCategory

    # Prefer chart names that match ledger EXTENDED_ACCOUNTS to avoid duplicate codes.
    categories = [
        ("TITHE", "Tithe", "Tithe", "TITHE", True),
        ("COMBINED", "Combined Offering", "Combined Offering", "COMBINED", True),
        ("THANKSGIVING", "Thanksgiving", "Thanksgiving Offering", "INCOME", False),
        ("BUILDING", "Building Fund", "Building Fund", "INCOME", False),
        ("MISSION", "Mission Offering", "Mission Offering", "INCOME", False),
        ("WELFARE", "Welfare Fund", "Welfare Fund", "WELFARE_FUND", False),
        ("SPECIAL_PROJECT", "Special Project", "Special Project Income", "INCOME", False),
        ("YOUTH", "Youth Offering", "Youth Offering", "INCOME", False),
        ("SABBATH_SCHOOL", "Sabbath School", "Sabbath School Offering", "INCOME", False),
        ("WOMENS_MINISTRIES", "Women's Ministries", "Women's Ministries Offering", "INCOME", False),
        ("PLEDGE", "Pledge", "Pledge Income", "INCOME", False),
        (
            "DISTRICT_FUNERAL",
            "District Funeral",
            "District Funeral Holding",
            "INCOME",
            False,
        ),
    ]
    for code, label, account_name, acc_type, remit in categories:
        if acc_type in ("TITHE", "COMBINED"):
            account = Account.objects.get(church=church, account_type=acc_type)
        else:
            gl_code = code_for_name(account_name) or code
            account = Account.objects.filter(church=church, name=account_name).first()
            if account is None:
                account = Account.objects.create(
                    church=church,
                    name=account_name,
                    account_type=acc_type,
                    code=gl_code,
                    is_active=True,
                )
            elif not account.code:
                account.code = gl_code
                account.save(update_fields=["code"])
        OfferingCategory.objects.get_or_create(
            church=church,
            code=code,
            defaults={
                "name": label,
                "account": account,
                "remit_to_district": remit,
            },
        )


def ensure_district_funeral_offering_category(church):
    """Idempotent seed of the designated district-funeral holding category."""
    from .models import OfferingCategory

    create_default_offering_categories(church)
    return OfferingCategory.objects.get(church=church, code="DISTRICT_FUNERAL")


# ==========================================
# RECEIPT AUTO-APPROVAL (income SoD exception)
# ==========================================

# When a church policy leaves the limit blank, cap auto-approval at this amount
# instead of allowing unlimited maker self-approval.
DEFAULT_RECEIPT_AUTO_APPROVE_LIMIT = Decimal("500.00")

def get_or_create_treasury_approval_policy(church):
    """Church policy defaults: auto-approve enabled with a capped limit."""
    policy, created = TreasuryApprovalPolicy.objects.get_or_create(church=church)
    if created and policy.default_receipt_auto_approve_limit is None:
        policy.default_receipt_auto_approve_limit = DEFAULT_RECEIPT_AUTO_APPROVE_LIMIT
        policy.save(update_fields=["default_receipt_auto_approve_limit"])
    return policy


def effective_receipt_auto_approve_limit(user, church):
    """
    Return (enabled, limit).

    limit is None when unlimited; Decimal when capped (inclusive).
    User.max_receipt_auto_approve overrides the church default when set.
    """
    try:
        policy = church.treasury_approval_policy
        enabled = bool(policy.receipt_auto_approve_enabled)
        church_limit = policy.default_receipt_auto_approve_limit
    except TreasuryApprovalPolicy.DoesNotExist:
        enabled = True
        church_limit = None

    user_limit = getattr(user, "max_receipt_auto_approve", None)
    if user_limit is not None:
        return enabled, Decimal(str(user_limit))
    if church_limit is not None:
        return enabled, Decimal(str(church_limit))
    return enabled, DEFAULT_RECEIPT_AUTO_APPROVE_LIMIT


def receipt_should_auto_approve(user, church, amount):
    """True when income may be auto-approved under church/user policy."""
    enabled, limit = effective_receipt_auto_approve_limit(user, church)
    if not enabled:
        return False
    amount = Decimal(str(amount))
    if limit is None:
        return True
    return amount <= limit


@db_transaction.atomic
def auto_approve_receipt(transaction, user):
    """
    Approve a RECEIPT as the maker when within policy limit.

    Documented maker-checker exception for income; audit details mark auto_approved.
    """
    if transaction.transaction_type != "RECEIPT":
        raise ValueError("Only receipts can be auto-approved.")
    if transaction.locked:
        raise ValueError("Transaction is already locked.")
    if transaction.approval_status != "PENDING":
        raise ValueError("Transaction is not pending approval.")

    assert_period_open(transaction.church, transaction.date)
    validate_transaction_balance(transaction)
    transaction.approval_status = "APPROVED"
    transaction.locked = True
    transaction.approved_by = user
    transaction.approved_at = timezone.now()
    repo.save_transaction(
        transaction,
        update_fields=["approval_status", "locked", "approved_by", "approved_at"],
    )
    _log_audit(
        transaction.church,
        "APPROVE",
        user,
        transaction=transaction,
        details={
            "reference": transaction.reference,
            "auto_approved": True,
            "sod_exception": "receipt_auto_approve",
        },
    )
    _mark_cutoff_transferred_for_remittance(transaction)
    try:
        from church_system.perf_cache import invalidate_church_finance_caches

        invalidate_church_finance_caches(
            transaction.church_id,
            year=transaction.date.year,
            month=transaction.date.month,
        )
    except Exception:
        pass
    return transaction


def _notify_pending_journal(transaction):
    """In-app checker notice for PENDING journals; no-op when already approved."""
    try:
        from transactions.notifications import notify_pending_journal

        notify_pending_journal(transaction)
    except Exception:
        pass


def _notify_journal_outcome(transaction, *, approved, actor=None):
    try:
        from transactions.notifications import notify_journal_outcome

        notify_journal_outcome(transaction, approved=approved, actor=actor)
    except Exception:
        pass


# ==========================================
# RECORD RECEIPT (balanced double-entry)
# ==========================================

@db_transaction.atomic
def record_receipt(
    church,
    created_by,
    tithe_amount=Decimal("0.00"),
    combined_amount=Decimal("0.00"),
    income_amount=Decimal("0.00"),
    special_offerings=None,
    payment_account_type="CASH",
    description="",
    member=None,
    date=None,
):
    """
    Post a balanced receipt:
      DR Cash/Bank (+total)
      CR Tithe / Combined / Income / Special offerings (-amounts)

    Receipts within the church/user auto-approve limit are approved immediately
    (maker-checker exception for income). Larger amounts stay PENDING.

    Prefer record_receipt_by_category for the teller UI; this multi-amount API
    remains for imports, contributions, welfare, and classic mode.
    """
    special_offerings = special_offerings or {}
    special_total = sum(Decimal(str(v)) for v in special_offerings.values())
    total_received = tithe_amount + combined_amount + income_amount + special_total

    if total_received <= 0:
        raise ValueError("Receipt total must be greater than zero.")

    txn_date = resolve_transaction_date(church, date)
    assert_period_open(church, txn_date)
    assert_working_day_allows_posting(church, txn_date)

    trx = repo.create_transaction(
        transaction_type="RECEIPT",
        church=church,
        created_by=created_by,
        description=description,
        member=member,
        date=txn_date,
    )

    payment_account = _get_account(church, payment_account_type)
    _post_line(trx, payment_account, total_received)

    from remittance.services import post_offering_credit_lines, record_welfare_contribution

    if tithe_amount > 0:
        post_offering_credit_lines(trx, church, "TITHE", tithe_amount, as_of_date=txn_date)

    if combined_amount > 0:
        post_offering_credit_lines(trx, church, "COMBINED", combined_amount, as_of_date=txn_date)

    if income_amount > 0:
        _post_line(trx, _get_account(church, "INCOME"), -income_amount)

    for offering_code, amount in special_offerings.items():
        amount = Decimal(str(amount))
        if amount <= 0:
            continue
        from .models import OfferingCategory

        category = OfferingCategory.objects.get(church=church, code=offering_code)
        if offering_code == "WELFARE":
            post_offering_credit_lines(trx, church, "WELFARE", amount, as_of_date=txn_date)
            if member:
                record_welfare_contribution(
                    church,
                    member,
                    trx,
                    amount,
                    contribution_date=txn_date,
                    user=created_by,
                )
        else:
            _post_line(trx, category.account, -amount)

    validate_transaction_balance(trx)
    _log_audit(
        church,
        "CREATE",
        created_by,
        transaction=trx,
        details={"type": "RECEIPT", "total": str(total_received)},
    )
    if receipt_should_auto_approve(created_by, church, total_received):
        trx = auto_approve_receipt(trx, created_by)
    _notify_pending_journal(trx)
    return trx


@db_transaction.atomic
def record_receipt_by_category(
    church,
    created_by,
    category,
    amount,
    description="",
    member=None,
    date=None,
):
    """
    Post a single-category receipt using LedgerCategory defaults.

    Server re-resolves debit/credit from the category (never trust client IDs).
    Remittance tithe/combined/welfare categories keep policy splits via ledger posting.
    Auto-approve follows the same receipt rules as post_ledger_entry.
    """
    from ledger.services import build_entry_draft, post_ledger_entry

    if category is None:
        raise ValueError("A receipt category is required.")
    if getattr(category, "church_id", None) != church.pk:
        raise ValueError("Invalid category for this church.")
    if category.transaction_type != "RECEIPT":
        raise ValueError("Only receipt categories can be recorded here.")
    if not category.is_active:
        raise ValueError("This category is inactive.")

    draft = build_entry_draft(
        category=category,
        amount=amount,
        narration=description,
        entry_date=date,
        member=member,
    )
    # Idempotency is owned by the view (RECEIPT claim); do not double-claim here.
    return post_ledger_entry(church, created_by, draft, idempotency_key=None)


# ==========================================
# RECORD EXPENSE
# ==========================================

@db_transaction.atomic
def record_expense(
    church,
    created_by,
    amount,
    payment_account_type="CASH",
    description="",
    date=None,
    expense_account=None,
):
    amount = Decimal(str(amount))
    if amount <= 0:
        raise ValueError("Expense amount must be greater than zero.")

    txn_date = resolve_transaction_date(church, date)
    assert_period_open(church, txn_date)
    assert_working_day_allows_posting(church, txn_date)

    trx = repo.create_transaction(
        transaction_type="EXPENSE",
        church=church,
        created_by=created_by,
        description=description,
        date=txn_date,
    )

    _post_line(trx, _get_account(church, payment_account_type), -amount)
    expense_acct = expense_account or _get_account(church, "EXPENSE")
    if expense_acct.church_id != church.pk:
        raise ValueError("Expense account must belong to this church.")
    _post_line(trx, expense_acct, amount)

    validate_transaction_balance(trx)
    _log_audit(
        church,
        "CREATE",
        created_by,
        transaction=trx,
        details={"type": "EXPENSE", "amount": str(amount)},
    )
    _notify_pending_journal(trx)
    return trx


def record_designated_holding_remittance(
    church,
    created_by,
    holding_account,
    amount,
    payment_account_type="CASH",
    description="",
    date=None,
):
    """
    Send designated holdings (e.g. district funeral) to cash/bank.

    DR holding account, CR Cash/Bank. Journal stays PENDING for a checker.
    """
    amount = Decimal(str(amount))
    if amount <= 0:
        raise ValueError("Remittance amount must be greater than zero.")
    if holding_account is None or holding_account.church_id != church.pk:
        raise ValueError("Holding account must belong to this church.")
    txn_date = resolve_transaction_date(church, date)
    assert_period_open(church, txn_date)
    assert_working_day_allows_posting(church, txn_date)

    trx = repo.create_transaction(
        transaction_type="TRANSFER",
        church=church,
        created_by=created_by,
        description=description or "District funeral remittance",
        date=txn_date,
    )
    _post_line(trx, holding_account, amount)
    _post_line(trx, _get_account(church, payment_account_type), -amount)
    validate_transaction_balance(trx)
    _log_audit(
        church,
        "CREATE",
        created_by,
        transaction=trx,
        details={"type": "CAMPAIGN_REMIT", "amount": str(amount)},
    )
    _notify_pending_journal(trx)
    return trx


def record_expense_by_category(
    church,
    created_by,
    category,
    amount,
    description="",
    member=None,
    date=None,
):
    """Post a single-category expense using LedgerCategory debit/credit defaults.

    Server re-resolves accounts from the category. Expense stays pending until approved.
    """
    amount = Decimal(str(amount))
    if amount <= 0:
        raise ValueError("Expense amount must be greater than zero.")
    if category is None:
        raise ValueError("An expense category is required.")
    if getattr(category, "church_id", None) != church.pk:
        raise ValueError("Invalid category for this church.")
    if category.transaction_type != "EXPENSE":
        raise ValueError("Only expense categories can be recorded here.")
    if not category.is_active:
        raise ValueError("This category is inactive.")
    if category.requires_member and not member:
        raise ValueError("This category requires a member to be selected.")

    debit = category.default_debit_account
    credit = category.default_credit_account
    if debit.church_id != church.pk or credit.church_id != church.pk:
        raise ValueError("Category accounts must belong to this church.")

    txn_date = resolve_transaction_date(church, date)
    assert_period_open(church, txn_date)
    assert_working_day_allows_posting(church, txn_date)

    narration = (description or category.default_narration or category.name or "").strip()
    trx = repo.create_transaction(
        transaction_type="EXPENSE",
        church=church,
        created_by=created_by,
        description=narration,
        date=txn_date,
        member=member,
        ledger_category=category,
    )
    _post_line(trx, debit, amount)
    _post_line(trx, credit, -amount)

    validate_transaction_balance(trx)
    _log_audit(
        church,
        "CREATE",
        created_by,
        transaction=trx,
        details={
            "type": "EXPENSE",
            "amount": str(amount),
            "category": category.code,
        },
    )
    _notify_pending_journal(trx)
    return trx


# ==========================================
# RECORD TRANSFER (bank/cash or remittance)
# ==========================================

@db_transaction.atomic
def record_transfer(
    church,
    created_by,
    from_account_type,
    to_account_type,
    amount,
    description="",
    date=None,
):
    amount = Decimal(str(amount))
    if amount <= 0:
        raise ValueError("Transfer amount must be greater than zero.")

    txn_date = resolve_transaction_date(church, date)
    assert_period_open(church, txn_date)
    assert_working_day_allows_posting(church, txn_date)

    trx = repo.create_transaction(
        transaction_type="TRANSFER",
        church=church,
        created_by=created_by,
        description=description,
        date=txn_date,
    )

    _post_line(trx, _get_account(church, to_account_type), amount)
    _post_line(trx, _get_account(church, from_account_type), -amount)

    validate_transaction_balance(trx)
    _log_audit(
        church,
        "CREATE",
        created_by,
        transaction=trx,
        details={
            "type": "TRANSFER",
            "from": from_account_type,
            "to": to_account_type,
            "amount": str(amount),
        },
    )
    _notify_pending_journal(trx)
    return trx


# ==========================================
# DISTRICT REMITTANCE
# ==========================================

@db_transaction.atomic
def record_district_remittance(
    church,
    created_by,
    amount,
    payment_account_type="BANK",
    month_date=None,
    description="District remittance",
):
    """
    Step 3 of remittance: bank/cash payment that clears remit payables.

    Workflow:
      1. Receipts credit Tithe/Combined Remittance Payable (policy split)
      2. TRF_*_REMIT / settlement moves liability to hierarchy clearing accounts
      3. This function pays district from Bank/Cash:
           DR district clearing (if settlement posted) and/or remit payable
           CR Bank/Cash

    Use this when cash actually leaves the church.
    """
    from remittance.services import (
        build_remittance_payment_debits,
        outstanding_district_remittance_parts,
    )

    month_date = month_date.replace(day=1) if month_date else None
    cutoff = generate_monthly_cutoff(church, month_date) if month_date else None

    if cutoff:
        cutoff = (
            MonthlyCutoff.objects.select_for_update()
            .filter(pk=cutoff.pk)
            .first()
        )
        if cutoff is None:
            raise ValueError("Monthly cutoff could not be locked for remittance.")
        if cutoff.transferred:
            outstanding = outstanding_district_remittance_parts(church)
            if outstanding["total"] <= 0:
                raise ValueError(
                    f"District remittance for {month_date.strftime('%B %Y')} has already been transferred."
                )
        pending_remit = FinancialAuditLog.objects.filter(
            church=church,
            action="REMIT",
            details__cutoff_id=str(cutoff.pk),
            transaction__approval_status="PENDING",
        ).select_related("transaction").exclude(
            transaction__isnull=True,
        ).exclude(
            transaction__is_voided=True,
        )
        if pending_remit.exists():
            raise ValueError(
                f"A remittance for {month_date.strftime('%B %Y')} is already pending approval."
            )

    outstanding = outstanding_district_remittance_parts(church)
    if cutoff:
        tithe_part = outstanding["tithe"]
        combined_part = outstanding["combined"]
        amount = outstanding["total"]
    else:
        amount = Decimal(str(amount))
        tithe_part = amount
        combined_part = Decimal("0.00")

    if amount <= 0:
        raise ValueError("Remittance amount must be greater than zero.")

    posting_date = resolve_transaction_date(church)
    assert_period_open(church, posting_date)
    assert_working_day_allows_posting(church, posting_date)

    trx = repo.create_transaction(
        transaction_type="TRANSFER",
        church=church,
        created_by=created_by,
        description=description,
        date=posting_date,
    )

    fund_by_offering = {"TITHE": "TITHE_TRUST", "COMBINED": "COMBINED_TRUST"}
    for offering_type, part in (("TITHE", tithe_part), ("COMBINED", combined_part)):
        if part <= 0:
            continue
        for account, debit_amount in build_remittance_payment_debits(
            church, offering_type, part
        ):
            _post_line(
                trx,
                account,
                debit_amount,
                fund=fund_by_offering[offering_type],
            )

    _post_line(trx, _get_account(church, payment_account_type), -amount)

    validate_transaction_balance(trx)

    if cutoff:
        _log_audit(
            church,
            "REMIT",
            created_by,
            transaction=trx,
            details={
                "amount": str(amount),
                "month": str(month_date),
                "cutoff_id": str(cutoff.pk),
            },
        )
    else:
        _log_audit(
            church,
            "REMIT",
            created_by,
            transaction=trx,
            details={"amount": str(amount), "month": str(month_date)},
        )
    _notify_pending_journal(trx)
    return trx


# ==========================================
# APPROVE / REJECT
# ==========================================


def resolve_journal_checker(maker, *candidates):
    """Return the first candidate user distinct from maker, or None.

    Identity-only. Do not use this as general-ledger approval authority.
    Module journals must use ``resolve_authorized_journal_checker``.
    """
    maker_id = getattr(maker, "pk", maker) if maker is not None else None
    for candidate in candidates:
        if candidate is None:
            continue
        candidate_id = getattr(candidate, "pk", candidate)
        if maker_id is None or candidate_id != maker_id:
            return candidate
    return None


def resolve_authorized_journal_checker(transaction, *candidates):
    """First candidate who is not the maker and may decide this journal.

    Uses ``actor_may_decide`` (org scope, ``approve_transactions`` or a valid
    in-scope delegation, District Administrator blocked). Maker is skipped so
    the ``approve_transaction`` superadmin self-approve break-glass is not
    broadened on this path. Ineligible candidates are skipped; None means fail
    closed (no authorized checker).
    """
    from approvals.services import actor_may_decide

    maker = getattr(transaction, "created_by", None)
    maker_id = getattr(maker, "pk", maker) if maker is not None else None
    for candidate in candidates:
        if candidate is None:
            continue
        candidate_id = getattr(candidate, "pk", candidate)
        if maker_id is not None and candidate_id == maker_id:
            continue
        if actor_may_decide(candidate, transaction):
            return candidate
    return None


DEPRECIATION_GENERIC_APPROVAL_REFUSED = (
    "This journal is linked to a depreciation register entry and cannot be "
    "approved from the generic approval queue. Approve it only through the "
    "depreciation posting workflow so the asset register is updated with the "
    "journal."
)

UNLINKED_CAPITAL_GENERIC_APPROVAL_REFUSED = (
    "This CAPITAL journal is not linked to a depreciation register entry. "
    "Generic approval is refused because source module cannot be established "
    "from durable relationships. Approve depreciation only through the "
    "depreciation workflow. Acquisition and disposal journals must use those "
    "module workflows after linking the asset acquisition or disposal FK."
)

UNLINKED_CAPITAL_MODULE_APPROVAL_REFUSED = (
    "This CAPITAL journal is not linked to an asset acquisition or disposal "
    "record. Module approval is refused because the journal cannot be "
    "distinguished from unresolved historical CAPITAL. Link "
    "acquisition_transaction or disposal_transaction before calling "
    "approve_module_journal. Depreciation journals must use the depreciation "
    "workflow."
)


def transaction_links_depreciation_entry(transaction) -> bool:
    """True when an AssetDepreciationEntry.transaction FK points at this journal."""
    from assets.models import AssetDepreciationEntry

    pk = getattr(transaction, "pk", None)
    if pk is None:
        return False
    return AssetDepreciationEntry.objects.filter(transaction_id=pk).exists()


def transaction_links_asset_acquisition_or_disposal(transaction) -> bool:
    """True when a same-church FixedAsset acquisition or disposal FK points here.

    Church must match the journal. Does not prove the journal was created by
    acquisition/disposal posting; ORM/SQL can still attach a same-church
    CAPITAL row. Description, amount, date, and asset code are not used.
    """
    from django.db.models import Q

    from assets.models import FixedAsset

    pk = getattr(transaction, "pk", None)
    church_id = getattr(transaction, "church_id", None)
    if pk is None or church_id is None:
        return False
    return FixedAsset.objects.filter(
        Q(acquisition_transaction_id=pk) | Q(disposal_transaction_id=pk),
        church_id=church_id,
    ).exists()


def _refuse_module_capital_or_depreciation(locked):
    """Refuse linked depreciation and unlinked CAPITAL on the module path.

    CAPITAL is allowed only when an asset already points at the journal via
    acquisition_transaction or disposal_transaction. Identity is not inferred
    from description, amount, date, or asset code.
    """
    if transaction_links_depreciation_entry(locked):
        raise ValueError(DEPRECIATION_GENERIC_APPROVAL_REFUSED)
    if getattr(locked, "transaction_type", None) != "CAPITAL":
        return
    if not transaction_links_asset_acquisition_or_disposal(locked):
        raise ValueError(UNLINKED_CAPITAL_MODULE_APPROVAL_REFUSED)


def _refuse_generic_capital_or_depreciation(locked):
    """Fail closed for generic queue/admin/service approval of CAPITAL.

    Linked depreciation journals stay on the depreciation workflow.
    Unlinked CAPITAL (including ordinary capital and unresolved historical
    candidates) cannot be distinguished without a source-module FK, so generic
    approval is refused. Linked acquisition/disposal CAPITAL is also refused
    here; those journals use approve_module_journal after the asset FK is set.
    """
    if transaction_links_depreciation_entry(locked):
        raise ValueError(DEPRECIATION_GENERIC_APPROVAL_REFUSED)
    if getattr(locked, "transaction_type", None) == "CAPITAL":
        raise ValueError(UNLINKED_CAPITAL_GENERIC_APPROVAL_REFUSED)


def _lock_transaction_for_approval(transaction):
    return (
        Transaction.objects.select_for_update()
        .select_related("church")
        .get(pk=transaction.pk)
    )


@db_transaction.atomic
def _commit_journal_approval(transaction, user):
    """Apply APPROVED/locked for a linked depreciation journal.

    Caller must be the authenticated actor (the only candidate). The journal
    must already have an AssetDepreciationEntry.transaction FK. Generic queue
    callers must use approve_transaction, which refuses that FK.
    """
    locked = _lock_transaction_for_approval(transaction)
    if not transaction_links_depreciation_entry(locked):
        raise ValueError(DEPRECIATION_GENERIC_APPROVAL_REFUSED)
    resolved = resolve_authorized_journal_checker(locked, user)
    if resolved is None or resolved.pk != getattr(user, "pk", None):
        raise ValueError(
            "Only an authenticated authorized checker other than the maker "
            "may approve a linked depreciation journal."
        )
    return _apply_journal_approval(locked, resolved)


def _apply_journal_approval(locked, user):
    if locked.approval_status == "APPROVED" and locked.locked:
        return locked
    if locked.locked:
        raise ValueError("Transaction is already locked.")
    from approvals.services import actor_may_decide

    if not actor_may_decide(user, locked):
        raise PermissionDenied(
            "Not authorized to approve this journal. Requires approve_transactions "
            "or a valid in-scope delegation; District Administrator cannot decide."
        )
    _assert_not_self_maker(locked, user, "approve")

    assert_period_open(locked.church, locked.date)
    validate_transaction_balance(locked)
    locked.approval_status = "APPROVED"
    locked.locked = True
    locked.approved_by = user
    locked.approved_at = timezone.now()
    repo.save_transaction(
        locked,
        update_fields=["approval_status", "locked", "approved_by", "approved_at"],
    )
    _log_audit(
        locked.church,
        "APPROVE",
        user,
        transaction=locked,
        details={"reference": locked.reference},
    )
    _mark_cutoff_transferred_for_remittance(locked)
    try:
        from church_system.perf_cache import invalidate_church_finance_caches

        invalidate_church_finance_caches(
            locked.church_id,
            year=locked.date.year,
            month=locked.date.month,
        )
    except Exception:
        pass

    approved_actor = user
    approved_trx = locked

    def _notify_after_commit():
        try:
            from remittance.inbound_receipt import create_inbound_receipt_for_approved_remittance
            from remittance.notifications import notify_district_remittance_payment_approved

            create_inbound_receipt_for_approved_remittance(approved_trx)
            notify_district_remittance_payment_approved(
                approved_trx, approved_by=approved_actor
            )
        except Exception:
            pass
        _notify_journal_outcome(approved_trx, approved=True, actor=approved_actor)

    db_transaction.on_commit(_notify_after_commit)
    return locked


@db_transaction.atomic
def approve_module_journal(transaction, *checker_candidates):
    """
    Approve a module-created PENDING journal when an authorized checker
    distinct from created_by is available.

    Candidates are evaluated with ``actor_may_decide`` for this journal.
    Module posting permission is not GL approval authority.

    Returns the transaction (still PENDING when no eligible checker is found).
    Callers inside an atomic block must not mark module registers posted unless
    the journal is APPROVED. Journals linked to AssetDepreciationEntry are
    refused. Unlinked CAPITAL is refused (cannot be distinguished from
    unresolved historical depreciation). Acquisition/disposal must persist
    the asset FK before calling this helper.
    """
    locked = _lock_transaction_for_approval(transaction)
    if locked.approval_status == "APPROVED" and locked.locked:
        return locked
    _refuse_module_capital_or_depreciation(locked)
    checker = resolve_authorized_journal_checker(locked, *checker_candidates)
    if checker is None:
        return locked
    return _apply_journal_approval(locked, checker)


@db_transaction.atomic
def approve_transaction(transaction, user):
    locked = _lock_transaction_for_approval(transaction)
    if locked.approval_status == "APPROVED" and locked.locked:
        return locked
    _refuse_generic_capital_or_depreciation(locked)
    return _apply_journal_approval(locked, user)


def _mark_cutoff_transferred_for_remittance(transaction):
    """Mark monthly cut-off complete only when district payable/clearing is cleared."""
    from remittance.services import outstanding_district_remittance_parts

    audit = selectors.remittance_audit_for_transaction(transaction)
    if not audit:
        return
    remaining = outstanding_district_remittance_parts(transaction.church)["total"]
    transferred = remaining <= 0
    cutoff_id = (audit.details or {}).get("cutoff_id")
    month = (audit.details or {}).get("month")
    transfer_date = timezone.now().date() if transferred else None
    if cutoff_id:
        repo.set_monthly_cutoff_transfer_state(
            cutoff_id=cutoff_id,
            transferred=transferred,
            transfer_date=transfer_date,
        )
        return
    if month:
        repo.set_monthly_cutoff_transfer_state(
            church=transaction.church,
            month=month,
            transferred=transferred,
            transfer_date=transfer_date,
        )


def _assert_not_self_maker(transaction, user, verb):
    """SoD: maker cannot approve, reject, or void their own journal except institutional superadmin."""
    maker_id = getattr(transaction, "created_by_id", None)
    if maker_id and user and maker_id == user.id and not is_superadmin(user):
        raise ValueError(f"Creator cannot {verb} their own transaction.")


@db_transaction.atomic
def reject_transaction(transaction, user, reason=""):
    if transaction.locked:
        raise ValueError("Transaction is already locked.")
    _assert_not_self_maker(transaction, user, "reject")

    transaction.approval_status = "REJECTED"
    transaction.locked = True
    transaction.approved_by = user
    transaction.approved_at = timezone.now()
    repo.save_transaction(
        transaction,
        update_fields=["approval_status", "locked", "approved_by", "approved_at"],
    )
    _log_audit(
        transaction.church,
        "REJECT",
        user,
        transaction=transaction,
        details={"reference": transaction.reference, "reason": reason},
    )
    _notify_journal_outcome(transaction, approved=False, actor=user)
    return transaction


@db_transaction.atomic
def void_transaction(transaction, user, reason=""):
    """Reverse an approved transaction by marking it REVERSED (excluded from books).

    Does not post an opposite journal. Report and balance queries already ignore
    ``is_voided`` journals, so marking reversed restores net books without clutter.

    INV-SOD-04 / CH-SEC-012: row-lock the original so concurrent reverses cannot race.
    """
    # Do not select_related nullable FKs (member) with FOR UPDATE — PostgreSQL
    # rejects locking the nullable side of an OUTER JOIN.
    locked = (
        Transaction.objects.select_for_update()
        .select_related("church")
        .get(pk=transaction.pk)
    )
    if locked.is_voided or locked.approval_status == "REVERSED":
        raise ValueError("Transaction is already reversed.")
    _assert_not_self_maker(locked, user, "void")
    if locked.approval_status != "APPROVED":
        raise ValueError("Only approved transactions can be reversed.")
    if locked.reversal_of_id:
        raise ValueError("Opposite-journal entries cannot be reversed this way.")
    if locked.reversals.exists():
        raise ValueError("Transaction already has a legacy opposite journal.")

    assert_period_open(locked.church, locked.date)
    validate_transaction_balance(locked)

    from remittance.welfare_services import void_welfare_for_transaction

    void_welfare_for_transaction(locked, user)

    locked.is_voided = True
    locked.approval_status = "REVERSED"
    locked.voided_at = timezone.now()
    locked.voided_by = user
    if reason:
        note = f"Reversed: {reason}"
        locked.description = (
            f"{locked.description} — {note}" if locked.description else note
        )
    repo.save_transaction(
        locked,
        update_fields=[
            "is_voided",
            "approval_status",
            "voided_at",
            "voided_by",
            "description",
        ],
    )
    _log_audit(
        locked.church,
        "VOID",
        user,
        transaction=locked,
        details={
            "reference": locked.reference,
            "reason": reason,
            "mode": "status_reversed",
        },
    )
    try:
        from church_system.perf_cache import invalidate_church_finance_caches

        invalidate_church_finance_caches(
            locked.church_id,
            year=locked.date.year,
            month=locked.date.month,
        )
    except Exception:
        pass
    return locked


# ==========================================
# MONTHLY CUTOFF
# ==========================================

def generate_monthly_cutoff(church, month_date):
    month_date = month_date.replace(day=1)
    approved_filter = {
        "transaction__church": church,
        "transaction__approval_status": "APPROVED",
        "transaction__is_voided": False,
        "transaction__date__month": month_date.month,
        "transaction__date__year": month_date.year,
    }

    tithe_total = abs(
        TransactionLine.objects.filter(
            account__account_type="TITHE_REMIT_PAYABLE",
            **approved_filter,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    combined_total = abs(
        TransactionLine.objects.filter(
            account__account_type="COMBINED_REMIT_PAYABLE",
            **approved_filter,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    cutoff, _ = MonthlyCutoff.objects.update_or_create(
        church=church,
        month=month_date,
        defaults={
            "total_tithe": tithe_total,
            "total_combined": combined_total,
        },
    )
    return cutoff


# ==========================================
# BANK RECONCILIATION HELPERS
# ==========================================

def compute_book_balance(church, bank_account, as_of_date):
    """Sum approved, non-voided transaction lines on a bank account up to a date."""
    total = TransactionLine.objects.filter(
        account=bank_account,
        transaction__church=church,
        transaction__approval_status="APPROVED",
        transaction__is_voided=False,
        transaction__date__lte=as_of_date,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    return total


@db_transaction.atomic
def create_bank_reconciliation(church, bank_account, statement_date, statement_balance, user, notes=""):
    """Start a bank reconciliation with unmatched ledger lines."""
    if bank_account.account_type != "BANK":
        raise ValueError("Account must be a bank account.")
    if bank_account.church_id != church.pk:
        raise ValueError("Bank account does not belong to this church.")

    book_balance = compute_book_balance(church, bank_account, statement_date)
    recon = BankReconciliation.objects.create(
        church=church,
        bank_account=bank_account,
        statement_date=statement_date,
        statement_balance=Decimal(str(statement_balance)),
        book_balance=book_balance,
        notes=notes,
    )

    lines = TransactionLine.objects.filter(
        account=bank_account,
        transaction__church=church,
        transaction__approval_status="APPROVED",
        transaction__is_voided=False,
        transaction__date__lte=statement_date,
    ).select_related("transaction").order_by("-transaction__date")

    matched_line_ids = BankReconciliationItem.objects.filter(
        is_matched=True,
        reconciliation__bank_account=bank_account,
        reconciliation__is_reconciled=True,
    ).values_list("transaction_line_id", flat=True)

    for line in lines.exclude(pk__in=matched_line_ids):
        BankReconciliationItem.objects.create(
            reconciliation=recon,
            transaction_line=line,
        )

    _log_audit(
        church,
        "CREATE",
        user,
        details={
            "type": "bank_reconciliation",
            "reconciliation_id": str(recon.pk),
            "statement_balance": str(statement_balance),
            "book_balance": str(book_balance),
        },
    )
    return recon


@db_transaction.atomic
def record_cash_count(
    church,
    user,
    *,
    count_date,
    counted_cash,
    counted_petty_cash=Decimal("0.00"),
    notes="",
    witness_name="",
):
    """Snapshot book cash/petty vs physical count. Does not post a journal."""
    if church is None:
        raise ValueError("A church is required to record a cash count.")
    count_date = count_date or timezone.localdate()
    cash_amt = _quantize_currency(counted_cash)
    petty_amt = _quantize_currency(counted_petty_cash or Decimal("0.00"))
    if cash_amt < 0 or petty_amt < 0:
        raise ValueError("Counted amounts cannot be negative.")

    from transactions.treasury import get_cash_position

    books = get_cash_position(church, as_of=count_date)
    book_cash = _quantize_currency(books["cash"])
    book_petty = _quantize_currency(books["petty_cash"])
    variance_cash = _quantize_currency(cash_amt - book_cash)
    variance_petty = _quantize_currency(petty_amt - book_petty)

    record = repo.create_cash_count(
        church=church,
        count_date=count_date,
        counted_cash=cash_amt,
        counted_petty_cash=petty_amt,
        book_cash=book_cash,
        book_petty_cash=book_petty,
        variance_cash=variance_cash,
        variance_petty_cash=variance_petty,
        notes=(notes or "").strip(),
        witness_name=(witness_name or "").strip(),
        counted_by=user,
    )
    _log_audit(
        church,
        "CREATE",
        user,
        details={
            "type": "cash_count",
            "cash_count_id": str(record.pk),
            "count_date": count_date.isoformat(),
            "counted_cash": str(cash_amt),
            "book_cash": str(book_cash),
            "variance_cash": str(variance_cash),
            "counted_petty_cash": str(petty_amt),
            "book_petty_cash": str(book_petty),
            "variance_petty_cash": str(variance_petty),
        },
    )
    return record


@db_transaction.atomic
def update_reconciliation_matches(reconciliation, matched_line_ids, user):
    """Mark selected ledger lines as matched on a reconciliation."""
    if reconciliation.is_reconciled:
        raise ValueError("Reconciliation is already finalized.")

    reconciliation.items.update(is_matched=False)
    if matched_line_ids:
        reconciliation.items.filter(
            transaction_line_id__in=matched_line_ids
        ).update(is_matched=True)

    matched_total = TransactionLine.objects.filter(
        pk__in=matched_line_ids,
        account=reconciliation.bank_account,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    reconciliation.book_balance = matched_total
    reconciliation.last_matched_by = user
    reconciliation.last_matched_at = timezone.now()
    reconciliation.save(
        update_fields=["book_balance", "last_matched_by", "last_matched_at"]
    )
    _log_audit(
        reconciliation.church,
        "UPDATE",
        user,
        details={
            "action": "match_reconciliation",
            "reconciliation_id": str(reconciliation.pk),
            "matched_line_count": len(matched_line_ids or []),
        },
    )
    return reconciliation


@db_transaction.atomic
def finalize_bank_reconciliation(reconciliation, user):
    """Mark reconciliation complete when balances align."""
    if reconciliation.is_reconciled:
        raise ValueError("Already reconciled.")

    matched_total = TransactionLine.objects.filter(
        reconciliation_items__reconciliation=reconciliation,
        reconciliation_items__is_matched=True,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    if matched_total != reconciliation.statement_balance:
        diff = reconciliation.statement_balance - matched_total
        raise ValueError(
            f"Matched ledger total (₵{matched_total}) does not equal "
            f"statement balance (₵{reconciliation.statement_balance}). Difference: ₵{diff}."
        )

    matcher_id = reconciliation.last_matched_by_id
    if matcher_id and matcher_id == user.pk:
        raise ValueError(
            "A different officer must finalize after matching (separation of duties). "
            "Ask another user with finalize reconciliation permission."
        )

    reconciliation.is_reconciled = True
    reconciliation.reconciled_by = user
    reconciliation.reconciled_at = timezone.now()
    reconciliation.book_balance = matched_total
    reconciliation.save(update_fields=["is_reconciled", "reconciled_by", "reconciled_at", "book_balance"])

    _log_audit(
        reconciliation.church,
        "UPDATE",
        user,
        details={
            "action": "finalize_reconciliation",
            "reconciliation_id": str(reconciliation.pk),
            "statement_date": str(reconciliation.statement_date),
        },
    )
    return reconciliation


# ==========================================
# REPORTING
# ==========================================

def budget_vs_actual(church, year):
    """Return budget lines with actual spend/income for the year."""
    from budgets.services import budget_vs_actual as _budget_vs_actual

    return _budget_vs_actual(church, year)
