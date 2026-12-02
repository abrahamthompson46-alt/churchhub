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
    # Sending church treasurer must not confirm their own payment.
    maker_id = receipt.transaction.created_by_id
    if maker_id and user.pk == maker_id:
        return False
    return True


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
        notify_inbound_receipt_confirmed(confirmed)

    db_transaction.on_commit(_notify)
    return locked