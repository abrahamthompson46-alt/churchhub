"""Hierarchy settlement posting (district through general conference)."""

from __future__ import annotations

from decimal import Decimal

from remittance import repositories as repo
from remittance import selectors
from remittance.services import RemittancePolicyError
from transactions import repositories as txn_repo


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))

# Supported upward ledger posting pairs (from → to).
HIERARCHY_POST_PAIRS = frozenset(
    {
        ("DISTRICT", "CONFERENCE"),
        ("CONFERENCE", "UNION"),
        ("UNION", "GENERAL_CONFERENCE"),
    }
)

_CHILD_LINK = {
    ("DISTRICT", "CONFERENCE"): ("CHURCH", "DISTRICT"),
    ("CONFERENCE", "UNION"): ("DISTRICT", "CONFERENCE"),
    ("UNION", "GENERAL_CONFERENCE"): ("CONFERENCE", "UNION"),
}


def pair_supported(batch) -> bool:
    return (batch.from_unit_type, batch.to_unit_type) in HIERARCHY_POST_PAIRS


def posted_child_batches(batch):
    from remittance.models import SettlementBatch

    child_from, child_to = _CHILD_LINK[(batch.from_unit_type, batch.to_unit_type)]
    return SettlementBatch.objects.filter(
        from_unit_type=child_from,
        to_unit_type=child_to,
        to_unit_id=batch.from_unit_id,
        offering_type=batch.offering_type,
        status="POSTED",
        period_start__lte=batch.period_end,
        period_end__gte=batch.period_start,
    ).order_by("from_unit_id")


def church_weights_for_batch(batch) -> list[tuple]:
    """Return (church_id, weight) rows for proportional remit allocation."""
    rows: list[tuple] = []
    for child in posted_child_batches(batch):
        if child.from_unit_type == "CHURCH":
            rows.append((child.from_unit_id, child.gross_received))
        else:
            for cb in selectors.posted_church_child_settlements(child):
                rows.append((cb.from_unit_id, cb.gross_received))
    return rows


def denomination_for_batch(batch):
    from church_system.denomination_scope import get_church_denomination

    church = any_church_under_unit(batch.from_unit_type, batch.from_unit_id)
    if church is None:
        return None
    return get_church_denomination(church)


def any_church_under_unit(unit_type, unit_id):
    from organization.models import Church

    if unit_type == "CHURCH":
        return Church.objects.filter(pk=unit_id).first()
    if unit_type == "DISTRICT":
        return Church.objects.filter(district_id=unit_id).first()
    if unit_type == "CONFERENCE":
        return Church.objects.filter(district__zone__conference_id=unit_id).first()
    if unit_type == "UNION":
        return Church.objects.filter(district__zone__conference__union_id=unit_id).first()
    if unit_type == "GENERAL_CONFERENCE":
        return Church.objects.filter(
            district__zone__conference__union__general_conference_id=unit_id
        ).first()
    return None


def upward_confirm_gate_enabled(denomination) -> bool:
    if denomination is None:
        return True
    return bool(getattr(denomination, "remittance_block_upward_without_confirm", True))


def post_hierarchy_settlement(batch, user):
    from ledger.services import seed_ledger_accounts
    from remittance.models import SettlementBatch
    from transactions.account_codes import get_remit_clearing_account
    from transactions.services import (
        _log_audit,
        approve_module_journal,
        assert_period_open,
        assert_working_day_allows_posting,
        validate_transaction_balance,
    )

    if not pair_supported(batch):
        raise RemittancePolicyError(
            "This hierarchy settlement pair cannot be posted to the ledger yet."
        )

    weights = church_weights_for_batch(batch)
    if not weights:
        raise RemittancePolicyError(
            "No posted child settlements to roll up for this period."
        )

    remit = batch.remit_amount
    gross = sum((w for _, w in weights), Decimal("0.00"))
    if remit <= 0 or gross <= 0:
        raise RemittancePolicyError("No settlement amount to post.")

    from_level = batch.from_unit_type
    to_level = batch.to_unit_type
    allocated = Decimal("0.00")
    posted_any = False
    church_rows = [r for r in weights if r[1] > 0]

    for index, (church_id, weight) in enumerate(church_rows):
        if index == len(church_rows) - 1:
            share = _quantize(remit - allocated)
        else:
            share = _quantize(weight * remit / gross)
            allocated += share
        if share <= 0:
            continue
        church = selectors.church_by_pk(church_id)
        seed_ledger_accounts(church)
        assert_period_open(church, batch.period_end)
        assert_working_day_allows_posting(church, batch.period_end)
        trx = txn_repo.create_transaction(
            transaction_type="TRANSFER",
            church=church,
            created_by=batch.created_by or user,
            description=(
                f"{from_level.title()} settlement {batch.get_offering_type_display()} "
                f"{batch.period_start} to {batch.period_end}"
            ),
            date=batch.period_end,
        )
        debit_account = get_remit_clearing_account(
            church, batch.offering_type, unit_level=from_level
        )
        credit_account = get_remit_clearing_account(
            church, batch.offering_type, unit_level=to_level
        )
        if debit_account.pk == credit_account.pk:
            raise RemittancePolicyError(
                f"{from_level} and {to_level} remittance clearing accounts must differ."
            )
        fund = f"{batch.offering_type}_TRUST"
        txn_repo.create_transaction_line(
            transaction=trx, account=debit_account, amount=share, fund=fund
        )
        txn_repo.create_transaction_line(
            transaction=trx, account=credit_account, amount=-share, fund=fund
        )
        validate_transaction_balance(trx)
        trx = approve_module_journal(trx, user)
        if trx.approval_status != "APPROVED":
            raise RemittancePolicyError(
                "Settlement journal requires an authorized checker other than "
                "the batch creator (approve_transactions or a valid in-scope "
                "delegation). Module posting permission is not general-ledger "
                "approval authority. The batch remains DRAFT."
            )
        _log_audit(
            church,
            "CREATE",
            user,
            transaction=trx,
            details={
                "type": "SETTLEMENT",
                "batch_id": str(batch.pk),
                "offering_type": batch.offering_type,
                "from_unit_type": from_level,
                "to_unit_type": to_level,
                "amount": str(share),
            },
        )
        repo.create_settlement_line(
            batch=batch,
            source_transaction=trx,
            amount=share,
            notes=f"{church.name} {from_level.lower()} roll-up",
        )
        posted_any = True

    if remit > 0 and not posted_any:
        raise RemittancePolicyError("Could not allocate settlement amount to church journals.")