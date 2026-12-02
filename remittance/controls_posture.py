"""Remittance posture summary for Enterprise controls (read-only)."""

from __future__ import annotations

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from permissions.scoping import get_manageable_churches


def build_remittance_controls_posture(user, *, request=None, days=30) -> dict:
    """
    Counts and recent rows for inbound confirm/dispute/override — scoped to user.
    """
    from church_system.church_scope import get_active_church
    from church_system.denomination_scope import get_user_denomination
    from remittance.hierarchy_posting import upward_confirm_gate_enabled
    from remittance.inbound_receipt import (
        inbound_confirm_settlements_url,
        inbound_receipt_source_label,
        pending_inbound_confirmations_count,
    )
    from remittance.models import RemittanceInboundReceipt
    from remittance.settlement_desk import list_settlement_desks
    from transactions.models import FinancialAuditLog

    since = timezone.now() - timedelta(days=days)
    churches = get_manageable_churches(user)
    church = get_active_church(request) if request is not None else None
    if church is None:
        church = getattr(user, "church", None)

    disputed_qs = RemittanceInboundReceipt.objects.filter(
        status=RemittanceInboundReceipt.STATUS_DISPUTED,
    ).select_related("source_church", "transaction", "settlement_batch")
    if churches.exists():
        disputed_qs = disputed_qs.filter(source_church__in=churches)
    else:
        disputed_qs = RemittanceInboundReceipt.objects.none()

    overrides_qs = FinancialAuditLog.objects.filter(
        details__upward_post_inbound_override=True,
        created_at__gte=since,
    ).select_related("performed_by", "church")
    if churches.exists():
        overrides_qs = overrides_qs.filter(church__in=churches)
    else:
        overrides_qs = FinancialAuditLog.objects.none()

    denom = get_user_denomination(user)
    pending = pending_inbound_confirmations_count(user)
    desks = list_settlement_desks(user, church=church)

    recent_disputed = []
    for receipt in disputed_qs.order_by("-confirmed_at", "-created_at")[:8]:
        recent_disputed.append(
            {
                "receipt": receipt,
                "from_label": inbound_receipt_source_label(receipt),
                "month": receipt.remittance_month,
                "amount": receipt.amount,
                "notes": (receipt.confirmation_notes or "")[:120],
            }
        )

    recent_overrides = []
    for log in overrides_qs.order_by("-created_at")[:8]:
        details = log.details or {}
        recent_overrides.append(
            {
                "when": log.created_at,
                "church": log.church,
                "actor": log.performed_by,
                "pending_count": details.get("pending_count"),
                "label": details.get("pending_label", ""),
                "batch_id": details.get("batch_id", ""),
            }
        )

    export_url = ""
    if request is not None:
        export_url = reverse("audit:remittance_posture_export") + f"?days={days}"

    return {
        "days": days,
        "export_url": export_url,
        "gate_enabled": upward_confirm_gate_enabled(denom),
        "pending_inbound": pending,
        "disputed_count": disputed_qs.count(),
        "override_count": overrides_qs.count(),
        "desk_count": len(desks),
        "recent_disputed": recent_disputed,
        "recent_overrides": recent_overrides,
        "settlements_incoming_url": inbound_confirm_settlements_url(user, church=church),
        "system_settings_url": reverse("accounts:system_settings"),
    }


def remittance_controls_export_rows(user, *, days=30):
    """CSV rows: disputed inbound receipts + upward-post gate overrides."""
    from remittance.hierarchy_posting import upward_confirm_gate_enabled
    from remittance.inbound_receipt import inbound_receipt_source_label
    from remittance.models import RemittanceInboundReceipt
    from transactions.models import FinancialAuditLog
    from church_system.denomination_scope import get_user_denomination

    since = timezone.now() - timedelta(days=days)
    churches = get_manageable_churches(user)
    denied = not churches.exists()

    disputed_qs = RemittanceInboundReceipt.objects.filter(
        status=RemittanceInboundReceipt.STATUS_DISPUTED,
    ).select_related("source_church", "transaction", "settlement_batch", "confirmed_by")
    if not denied:
        disputed_qs = disputed_qs.filter(source_church__in=churches)
    else:
        disputed_qs = RemittanceInboundReceipt.objects.none()

    overrides_qs = FinancialAuditLog.objects.filter(
        details__upward_post_inbound_override=True,
        created_at__gte=since,
    ).select_related("performed_by", "church")
    if not denied:
        overrides_qs = overrides_qs.filter(church__in=churches)
    else:
        overrides_qs = FinancialAuditLog.objects.none()

    denom = get_user_denomination(user)
    gate = "on" if upward_confirm_gate_enabled(denom) else "off"
    rows = []
    for receipt in disputed_qs.order_by("remittance_month", "source_church__name"):
        rows.append(
            [
                "disputed_inbound",
                receipt.confirmed_at.strftime("%Y-%m-%d %H:%M:%S") if receipt.confirmed_at else "",
                inbound_receipt_source_label(receipt),
                receipt.source_church.name if receipt.source_church_id else "",
                receipt.remittance_month.strftime("%Y-%m"),
                f"{receipt.amount:.2f}",
                receipt.confirmation_notes or "",
                receipt.confirmed_by.get_username() if receipt.confirmed_by_id else "",
                gate,
            ]
        )
    for log in overrides_qs.order_by("-created_at"):
        details = log.details or {}
        rows.append(
            [
                "upward_post_override",
                log.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                details.get("pending_label", ""),
                log.church.name if log.church_id else "",
                "",
                "",
                f"pending={details.get('pending_count', '')} batch={details.get('batch_id', '')}",
                log.performed_by.get_username() if log.performed_by_id else "",
                gate,
            ]
        )
    headers = [
        "record_type",
        "occurred_at",
        "source_label",
        "church",
        "remittance_month",
        "amount",
        "notes",
        "actor",
        "confirm_gate",
    ]
    return headers, rows