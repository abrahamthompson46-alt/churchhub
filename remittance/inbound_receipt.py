"""Inbound remittance receipts — district confirms church payments."""

from __future__ import annotations

from datetime import datetime
from django.db import transaction as db_transaction
from django.utils import timezone

from remittance import repositories as repo
from remittance import selectors
from remittance.models import RemittanceInboundReceipt
from remittance.notifications import (
    _remittance_amount,
    notify_inbound_receipt_confirmed,
)
from remittance.services import RemittancePolicyError, unit_in_user_scope


def _parse_remittance_month(raw):
    if not raw:
        return None
    text = str(raw).strip()[:10]
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            parsed = datetime.strptime(text, fmt).date()
            return parsed.replace(day=1)
        except ValueError:
            continue
    return None


@db_transaction.atomic
def create_inbound_receipt_for_approved_remittance(transaction):
    """Create a pending receipt when a district REMIT journal is approved."""
    from transactions.models import FinancialAuditLog

    church = transaction.church
    if church is None or church.district_id is None:
        return None
    if transaction.approval_status != "APPROVED":
        return None
    if not FinancialAuditLog.objects.filter(
        transaction=transaction,
        action="REMIT",
        church=church,
    ).exists():
        return None
    if hasattr(transaction, "remittance_inbound_receipt"):
        return transaction.remittance_inbound_receipt

    audit = (
        FinancialAuditLog.objects.filter(transaction=transaction, action="REMIT", church=church)
        .order_by("-created_at")
        .first()
    )
    details = (audit.details or {}) if audit else {}
    remittance_month = _parse_remittance_month(details.get("month")) or transaction.date.replace(
        day=1
    )
    amount = _remittance_amount(transaction)
    if amount <= 0:
        return None

    district = church.district
    receipt = repo.create_inbound_receipt(
        source_church=church,
        recipient_unit_type="DISTRICT",
        recipient_unit_id=district.pk,
        transaction=transaction,
        remittance_month=remittance_month,
        amount=amount,
        status=RemittanceInboundReceipt.STATUS_PENDING,
    )
    return receipt


@db_transaction.atomic
def create_inbound_receipt_for_posted_hierarchy_batch(batch):
    """Conference (or higher) confirms district settlement posting."""
    if batch.status != "POSTED":
        return None
    from remittance.hierarchy_posting import HIERARCHY_POST_PAIRS

    if (batch.from_unit_type, batch.to_unit_type) not in HIERARCHY_POST_PAIRS:
        return None
    if hasattr(batch, "inbound_receipt"):
        return batch.inbound_receipt
    amount = batch.remit_amount
    if amount <= 0:
        return None
    month = batch.period_start.replace(day=1)
    return repo.create_inbound_receipt(
        source_unit_type=batch.from_unit_type,
        source_unit_id=batch.from_unit_id,
        recipient_unit_type=batch.to_unit_type,
        recipient_unit_id=batch.to_unit_id,
        settlement_batch=batch,
        remittance_month=month,
        amount=amount,
        status=RemittanceInboundReceipt.STATUS_PENDING,
    )


def unconfirmed_inbound_for_district_period(district_id, period_start, period_end) -> int:
    return selectors.unconfirmed_church_inbound_count(
        district_id, period_start, period_end
    )


def pending_inbound_for_upward_post(batch):
    """Return (count, label) when unconfirmed inbound items affect an upward post."""
    from remittance.hierarchy_posting import pair_supported

    if not pair_supported(batch):
        return None
    if batch.from_unit_type == "DISTRICT":
        pending = unconfirmed_inbound_for_district_period(
            batch.from_unit_id, batch.period_start, batch.period_end
        )
        label = "church remittance payment(s)"
    else:
        pending = selectors.unconfirmed_inbound_to_recipient(
            batch.from_unit_type,
            batch.from_unit_id,
            batch.period_start,
            batch.period_end,
        )
        label = "inbound settlement(s)"
    if pending:
        return pending, label
    return None


def assert_upward_post_inbound_gate(batch) -> None:
    """When enabled on the denomination, block upward post until inbound receipts are confirmed."""
    from remittance.hierarchy_posting import (
        denomination_for_batch,
        upward_confirm_gate_enabled,
    )

    pending = pending_inbound_for_upward_post(batch)
    if not pending:
        return
    count, label = pending
    if not upward_confirm_gate_enabled(denomination_for_batch(batch)):
        return
    raise RemittancePolicyError(
        f"{count} {label} still await confirmation for this period. "
        f"Open Settlement Desk → Incoming and confirm before posting upward."
    )


def log_upward_post_inbound_override(batch, user, *, pending_count, label) -> None:
    """Audit when upward post proceeds with unconfirmed inbound (gate off)."""
    from remittance.hierarchy_posting import any_church_under_unit

    church = any_church_under_unit(batch.from_unit_type, batch.from_unit_id)
    if church is None:
        return
    from transactions.services import _log_audit

    _log_audit(
        church,
        "UPDATE",
        user,
        details={
            "upward_post_inbound_override": True,
            "batch_id": str(batch.pk),
            "pending_count": pending_count,
            "pending_label": label,
            "from_unit_type": batch.from_unit_type,
            "to_unit_type": batch.to_unit_type,
            "period_start": batch.period_start.isoformat(),
            "period_end": batch.period_end.isoformat(),
        },
    )


def assert_district_ready_for_upward_post(batch) -> None:
    """Backward-compatible alias."""
    assert_upward_post_inbound_gate(batch)


def pending_inbound_confirmations_count(user) -> int:
    return pending_inbound_receipts_for_user(user, limit=None).count()


def pending_inbound_receipts_for_user(user, *, church=None, limit=50):
    """Pending inbound receipts across all settlement desks the user may operate."""
    from django.db.models import Q

    from permissions.checks import can_post_settlements
    from remittance.settlement_desk import list_settlement_desks

    if not user or not user.is_authenticated or not can_post_settlements(user):
        return RemittanceInboundReceipt.objects.none()
    church = church or getattr(user, "church", None)
    desks = list_settlement_desks(user, church=church)
    if not desks:
        return RemittanceInboundReceipt.objects.none()
    scope = Q()
    for desk in desks:
        scope |= Q(
            recipient_unit_type=desk.unit_type,
            recipient_unit_id=desk.unit_id,
        )
    qs = (
        RemittanceInboundReceipt.objects.filter(
            scope,
            status=RemittanceInboundReceipt.STATUS_PENDING,
        )
        .select_related(
            "source_church",
            "transaction",
            "settlement_batch",
        )
        .order_by("created_at")
    )
    if limit is None:
        return qs
    return qs[:limit]


def inbound_confirm_settlements_url(user=None, *, receipt=None, church=None) -> str:
    """
    Deep link to Settlement desk → Confirm church remittances (specific row).

    Uses `?desk=` + `inbound=` and a fragment anchor so officers land on the
    pending confirmation row, not the Incoming settlements tab.
    """
    from django.urls import reverse

    if receipt is None and user is not None:
        receipt = pending_inbound_receipts_for_user(user, church=church, limit=1).first()
    if receipt is None:
        return reverse("remittance:settlements")
    base = reverse("remittance:settlements")
    query = (
        f"desk={receipt.recipient_unit_type}:{receipt.recipient_unit_id}"
        f"&inbound={receipt.pk}"
    )
    return f"{base}?{query}#inbound-receipt-{receipt.pk}"


def inbound_receipt_source_label(receipt) -> str:
    from remittance.services import resolve_unit_label

    if receipt.source_church_id:
        return receipt.source_church.name
    if receipt.source_unit_type and receipt.source_unit_id:
        return resolve_unit_label(receipt.source_unit_type, receipt.source_unit_id)
    return "—"


def inbound_receipt_maker_id(receipt) -> int | None:
    """User who recorded the church payment or posted the settlement batch."""
    if receipt.transaction_id:
        return receipt.transaction.created_by_id
    if receipt.settlement_batch_id:
        return receipt.settlement_batch.created_by_id
    return None


def can_confirm_inbound_receipt(user, receipt) -> bool:
    from permissions.checks import can_post_settlements

    if not user or not user.is_authenticated:
        return False
    if not can_post_settlements(user):
        return False
    if receipt.status != RemittanceInboundReceipt.STATUS_PENDING:
        return False
    if not unit_in_user_scope(
        user,
        receipt.recipient_unit_type,
        receipt.recipient_unit_id,
        church=receipt.source_church,
    ):
        return False
    maker_id = inbound_receipt_maker_id(receipt)
    if maker_id and user.pk == maker_id:
        return False
    return True


def can_dispute_inbound_receipt(user, receipt) -> bool:
    from permissions.checks import can_post_settlements

    if not can_post_settlements(user):
        return False
    if receipt.status != RemittanceInboundReceipt.STATUS_PENDING:
        return False
    return unit_in_user_scope(
        user,
        receipt.recipient_unit_type,
        receipt.recipient_unit_id,
        church=receipt.source_church,
    )


@db_transaction.atomic
def confirm_inbound_receipt(receipt, user, *, notes=""):
    locked = selectors.inbound_receipt_for_update(receipt.pk)
    if not can_confirm_inbound_receipt(user, locked):
        raise RemittancePolicyError("You cannot confirm this remittance receipt.")
    locked.status = RemittanceInboundReceipt.STATUS_CONFIRMED
    locked.confirmed_by = user
    locked.confirmed_at = timezone.now()
    locked.confirmation_notes = (notes or "").strip()
    repo.save_inbound_receipt(
        locked,
        update_fields=["status", "confirmed_by", "confirmed_at", "confirmation_notes"],
    )
    if locked.transaction_id and locked.source_church_id:
        from transactions.services import _log_audit

        _log_audit(
            locked.source_church,
            "UPDATE",
            user,
            transaction=locked.transaction,
            details={
                "inbound_receipt_confirm": True,
                "receipt_id": str(locked.pk),
                "amount": str(locked.amount),
                "month": locked.remittance_month.isoformat(),
                "notes": locked.confirmation_notes[:500],
            },
        )
    confirmed = locked

    def _notify():
        if confirmed.source_church_id:
            notify_inbound_receipt_confirmed(confirmed)

    db_transaction.on_commit(_notify)
    return locked


@db_transaction.atomic
def dispute_inbound_receipt(receipt, user, *, reason=""):
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise RemittancePolicyError("Enter a short reason for the dispute (at least 5 characters).")
    locked = selectors.inbound_receipt_for_update(receipt.pk)
    if not can_dispute_inbound_receipt(user, locked):
        raise RemittancePolicyError("You cannot dispute this remittance receipt.")
    locked.status = RemittanceInboundReceipt.STATUS_DISPUTED
    locked.confirmed_by = user
    locked.confirmed_at = timezone.now()
    locked.confirmation_notes = reason[:2000]
    repo.save_inbound_receipt(
        locked,
        update_fields=["status", "confirmed_by", "confirmed_at", "confirmation_notes"],
    )
    from remittance.notifications import notify_inbound_receipt_disputed

    disputed = locked

    def _notify():
        notify_inbound_receipt_disputed(disputed)

    db_transaction.on_commit(_notify)
    return locked