"""Church-month remittance close checklist for the remittance desk."""

from __future__ import annotations

from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from remittance.models import RemittanceInboundReceipt, SettlementBatch


def _inbound_confirm_url(receipt):
    from remittance.inbound_receipt import inbound_confirm_settlements_url

    return inbound_confirm_settlements_url(receipt=receipt)


def _user_can_confirm_inbound(user, receipt) -> bool:
    if not user or not receipt:
        return False
    from remittance.inbound_receipt import can_confirm_inbound_receipt

    return can_confirm_inbound_receipt(user, receipt)


def build_month_close_checklist(church, user, *, month_start, desk: dict) -> list[dict]:
    """
    Ordered steps for closing remittance for a calendar month at the church.

    Each step: key, label, detail, state (done|active|todo|optional), url (optional).
    """
    steps: list[dict] = []

    wd_open = bool(desk.get("working_day_open"))
    steps.append(
        {
            "key": "working_day",
            "label": _("Open working day"),
            "detail": _("Required before recording bank remittance."),
            "state": "done" if wd_open else "active",
            "url": reverse("transactions:period_list")
            if user and desk.get("can_open_working_day")
            else "",
        }
    )

    steps.append(
        {
            "key": "amounts",
            "label": _("Confirm amounts due"),
            "detail": desk.get("period_label", ""),
            "state": "done",
            "url": "",
        }
    )

    settlement_posted = SettlementBatch.objects.filter(
        from_unit_type="CHURCH",
        from_unit_id=church.pk,
        status="POSTED",
        period_start__lte=month_start,
        period_end__gte=month_start,
    ).exists()
    settle_url = desk.get("settlement_url", "")
    steps.append(
        {
            "key": "settlement",
            "label": _("Post settlement (ledger reclass)"),
            "detail": _("Optional — moves payable to district clearing; not cash."),
            "state": "done" if settlement_posted else "optional",
            "url": settle_url,
        }
    )

    pending_payment = bool(desk.get("pending_payment"))
    remaining = desk.get("remaining") or 0
    transferred = bool(desk.get("transferred"))
    remit_done = remaining <= 0 and (transferred or not pending_payment)
    remit_active = wd_open and remaining > 0 and not pending_payment
    remit_state = "done" if remit_done else ("active" if remit_active else "todo")
    if pending_payment:
        remit_state = "active"
    steps.append(
        {
            "key": "bank_remit",
            "label": _("Record bank remittance"),
            "detail": _("Checker approves journal — cash leaves church."),
            "state": remit_state,
            "url": (
                reverse("transactions:record_remittance")
                + f"?month={month_start.isoformat()}"
                if desk.get("can_remit")
                else ""
            ),
        }
    )
    if pending_payment:
        steps.append(
            {
                "key": "approve_remit",
                "label": _("Approve remittance journal"),
                "detail": _("Awaiting checker sign-off."),
                "state": "active",
                "url": desk.get("approvals_url") or "",
            }
        )

    receipt = (
        RemittanceInboundReceipt.objects.filter(
            source_church=church,
            remittance_month=month_start,
        )
        .order_by("-created_at")
        .first()
    )
    if receipt:
        if receipt.status == RemittanceInboundReceipt.STATUS_CONFIRMED:
            confirm_state = "done"
            confirm_detail = _("District confirmed bank receipt.")
        elif receipt.status == RemittanceInboundReceipt.STATUS_DISPUTED:
            confirm_state = "active"
            confirm_detail = _("District disputed — resolve with district treasurer.")
        else:
            confirm_state = "active"
            confirm_detail = _("District must confirm funds in bank (separate officer).")
        confirm_url = ""
        actor_hint = ""
        if receipt and receipt.status == RemittanceInboundReceipt.STATUS_PENDING:
            if _user_can_confirm_inbound(user, receipt):
                confirm_url = _inbound_confirm_url(receipt)
            else:
                actor_hint = _(
                    "Sign in as a district treasurer who did not record this payment "
                    "(demo: board.district)."
                )
        steps.append(
            {
                "key": "district_confirm",
                "label": _("District confirms receipt"),
                "detail": confirm_detail,
                "state": confirm_state,
                "url": confirm_url,
                "actor_hint": actor_hint,
            }
        )

    return steps