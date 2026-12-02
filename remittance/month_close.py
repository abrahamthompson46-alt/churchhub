"""Church-month remittance close checklist for the remittance desk."""

from __future__ import annotations

from django.urls import reverse

from remittance.models import RemittanceInboundReceipt, SettlementBatch


def _inbound_confirm_url(receipt):
    from remittance.inbound_receipt import inbound_confirm_settlements_url

    return inbound_confirm_settlements_url(receipt=receipt)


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
            "label": "Open working day",
            "detail": "Required before recording bank remittance.",
            "state": "done" if wd_open else "active",
            "url": reverse("transactions:period_list")
            if user and desk.get("can_open_working_day")
            else "",
        }
    )

    steps.append(
        {
            "key": "amounts",
            "label": "Confirm amounts due",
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
            "label": "Post settlement (ledger reclass)",
            "detail": "Optional — moves payable to district clearing; not cash.",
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
            "label": "Record bank remittance",
            "detail": "Checker approves journal — cash leaves church.",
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
                "label": "Approve remittance journal",
                "detail": "Awaiting checker sign-off.",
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
            confirm_detail = "District confirmed bank receipt."
        elif receipt.status == RemittanceInboundReceipt.STATUS_DISPUTED:
            confirm_state = "active"
            confirm_detail = "District disputed — resolve with district treasurer."
        else:
            confirm_state = "active"
            confirm_detail = "District must confirm funds received."
        steps.append(
            {
                "key": "district_confirm",
                "label": "District confirms receipt",
                "detail": confirm_detail,
                "state": confirm_state,
                "url": _inbound_confirm_url(receipt) if desk.get("can_settle") and receipt else "",
            }
        )

    return steps