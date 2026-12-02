"""In-app notifications for hierarchy remittance and welfare events."""

from __future__ import annotations

from decimal import Decimal

from django.db.models import Q
from django.urls import reverse

from accounts.models import User
from dashboard.services import notify_user, notify_users
from permissions.checks import (
    can_approve_welfare,
    can_manage_settlements,
    can_manage_welfare_cases,
    can_view_remittance,
)
from permissions.scoping import get_manageable_churches


def recipients_for_district(district):
    """Users who may view incoming remittances for a district."""
    if district is None:
        return []
    qs = (
        User.objects.filter(is_active=True, is_platform_user=False)
        .filter(Q(scope_district_id=district.pk) | Q(church__district_id=district.pk))
        .distinct()
    )
    return [u for u in qs if can_manage_settlements(u) or can_view_remittance(u)]


def _welfare_officers_for_church(church, *, exclude_user=None):
    if church is None:
        return []
    exclude_id = getattr(exclude_user, "pk", None)
    qs = User.objects.filter(is_active=True, is_platform_user=False)
    district_id = getattr(church, "district_id", None)
    if district_id:
        qs = qs.filter(Q(church_id=church.pk) | Q(scope_district_id=district_id))
    else:
        qs = qs.filter(church_id=church.pk)
    out = []
    for user in qs.distinct():
        if exclude_id and user.pk == exclude_id:
            continue
        if not (can_approve_welfare(user) or can_manage_welfare_cases(user)):
            continue
        if get_manageable_churches(user).filter(pk=church.pk).exists():
            out.append(user)
    return out


def _remittance_amount(transaction) -> Decimal:
    total = Decimal("0")
    for line in transaction.lines.select_related("account").all():
        if line.account.account_type in ("CASH", "BANK") and line.amount < 0:
            total += abs(line.amount)
    return total


def notify_district_remittance_payment_approved(transaction, *, approved_by):
    """
    Notify district-scoped officers when a church remittance payment is approved
    (cash/bank has left the church).
    """
    from transactions.models import FinancialAuditLog

    church = transaction.church
    district = getattr(church, "district", None)
    if district is None:
        return []
    if not FinancialAuditLog.objects.filter(
        transaction=transaction, action="REMIT", church=church
    ).exists():
        return []

    amount = _remittance_amount(transaction)
    if amount <= 0:
        return []

    recipients = recipients_for_district(district)
    if not recipients:
        return []

    from remittance.inbound_receipt import inbound_confirm_settlements_url
    from remittance.models import RemittanceInboundReceipt

    receipt = (
        RemittanceInboundReceipt.objects.filter(transaction=transaction).first()
        if hasattr(transaction, "pk")
        else None
    )
    url = inbound_confirm_settlements_url(receipt=receipt) if receipt else inbound_confirm_settlements_url()
    month_label = transaction.date.strftime("%B %Y")
    notify_users(
        recipients,
        f"Remittance received — {church.name}",
        f"{church.name} completed a district remittance payment of {amount:.2f} "
        f"for {month_label} (approved by {approved_by.get_full_name() or approved_by.username}). "
        "Confirm receipt on the settlement desk once funds are in the district account.",
        category="FINANCE",
        action_url=url,
        event_key=f"remittance.payment.{transaction.pk}",
    )
    return recipients


def notify_inbound_receipt_confirmed(receipt):
    """Notify the sending church treasurer that the district confirmed bank receipt."""
    maker = receipt.transaction.created_by
    if not maker or not maker.is_active:
        return None
    url = reverse("transactions:transaction_detail", args=[receipt.transaction_id])
    month_label = receipt.remittance_month.strftime("%B %Y")
    return notify_user(
        maker,
        f"Remittance confirmed — {receipt.source_church.name}",
        f"District confirmed receipt of {receipt.amount:.2f} for {month_label}.",
        category="FINANCE",
        action_url=url,
        event_key=f"remittance.confirm.{receipt.pk}",
    )


def notify_inbound_receipt_disputed(receipt):
    """Notify church treasurer when district disputes a remittance receipt."""
    if not receipt.source_church_id or not receipt.transaction_id:
        return None
    maker = receipt.transaction.created_by
    if not maker or not maker.is_active:
        return None
    url = reverse("transactions:transaction_detail", args=[receipt.transaction_id])
    month_label = receipt.remittance_month.strftime("%B %Y")
    return notify_user(
        maker,
        f"Remittance disputed — {receipt.source_church.name}",
        f"District disputed the {receipt.amount:.2f} remittance for {month_label}. "
        f"Reason: {receipt.confirmation_notes[:200]}",
        category="FINANCE",
        action_url=url,
        event_key=f"remittance.dispute.{receipt.pk}",
    )


def notify_district_settlement_posted(batch, *, church):
    """Notify district when a church posts a settlement (ledger reclass, pre-cash)."""
    if batch.status != "POSTED" or batch.from_unit_type != "CHURCH":
        return []
    district = getattr(church, "district", None)
    if district is None or str(batch.to_unit_id) != str(district.pk):
        return []

    recipients = recipients_for_district(district)
    if not recipients:
        return []

    url = reverse("remittance:settlements") + f"?desk=DISTRICT:{district.pk}"
    notify_users(
        recipients,
        f"Settlement posted — {church.name}",
        f"{church.name} posted {batch.get_offering_type_display()} settlement "
        f"({batch.period_start} to {batch.period_end}): gross {batch.gross_received:.2f}. "
        f"Await bank remittance payment for cash to leave the church.",
        category="FINANCE",
        action_url=url,
        event_key=f"settlement.posted.{batch.pk}",
    )
    return recipients


def recipients_for_hierarchy_unit(unit_type, unit_id):
    """Officers who may confirm inbound remittances at a hierarchy desk."""
    from organization.models import Church, Conference, District, GeneralConference, Union

    if not unit_id:
        return []
    qs = User.objects.filter(is_active=True, is_platform_user=False)
    if unit_type == "DISTRICT":
        return recipients_for_district(District.objects.filter(pk=unit_id).first())
    if unit_type == "CONFERENCE":
        conference = Conference.objects.filter(pk=unit_id).first()
        if conference is None:
            return []
        church_ids = Church.objects.filter(
            district__zone__conference_id=conference.pk
        ).values_list("pk", flat=True)
        qs = qs.filter(Q(scope_conference_id=conference.pk) | Q(church_id__in=list(church_ids)))
    elif unit_type == "UNION":
        union = Union.objects.filter(pk=unit_id).first()
        if union is None:
            return []
        church_ids = Church.objects.filter(
            district__zone__conference__union_id=union.pk
        ).values_list("pk", flat=True)
        qs = qs.filter(Q(scope_union_id=union.pk) | Q(church_id__in=list(church_ids)))
    elif unit_type == "GENERAL_CONFERENCE":
        gc = GeneralConference.objects.filter(pk=unit_id).first()
        if gc is None:
            return []
        church_ids = Church.objects.filter(
            district__zone__conference__union__general_conference_id=gc.pk
        ).values_list("pk", flat=True)
        qs = qs.filter(
            Q(scope_general_conference_id=gc.pk) | Q(church_id__in=list(church_ids))
        )
    else:
        return []
    return [u for u in qs.distinct() if can_manage_settlements(u) or can_view_remittance(u)]


def notify_hierarchy_settlement_posted(batch):
    """Notify recipient-scoped officers when an upward settlement posts."""
    from remittance.hierarchy_posting import HIERARCHY_POST_PAIRS
    from remittance.services import resolve_unit_label

    if batch.status != "POSTED":
        return []
    if (batch.from_unit_type, batch.to_unit_type) not in HIERARCHY_POST_PAIRS:
        return []
    recipients = recipients_for_hierarchy_unit(batch.to_unit_type, batch.to_unit_id)
    if not recipients:
        return []
    from remittance.inbound_receipt import inbound_confirm_settlements_url
    from remittance.models import RemittanceInboundReceipt

    to_label = resolve_unit_label(batch.to_unit_type, batch.to_unit_id)
    receipt = (
        RemittanceInboundReceipt.objects.filter(settlement_batch=batch).first()
        if batch.pk
        else None
    )
    url = (
        inbound_confirm_settlements_url(receipt=receipt)
        if receipt and receipt.status == RemittanceInboundReceipt.STATUS_PENDING
        else reverse("remittance:settlements")
        + f"?desk={batch.to_unit_type}:{batch.to_unit_id}"
    )
    notify_users(
        recipients,
        f"Settlement posted — {to_label}",
        f"{batch.get_offering_type_display()} {batch.from_unit_type.lower()} settlement "
        f"({batch.period_start} to {batch.period_end}) remit {batch.remit_amount:.2f}. "
        f"Confirm receipt once funds are in the {batch.to_unit_type.replace('_', ' ').lower()} account.",
        category="FINANCE",
        action_url=url,
        event_key=f"settlement.posted.{batch.pk}",
    )
    return recipients


def notify_welfare_case_submitted(case):
    url = reverse("remittance:welfare_case_detail", args=[case.pk])
    recipients = _welfare_officers_for_church(case.church, exclude_user=case.created_by)
    if not recipients:
        return []
    notify_users(
        recipients,
        f"Welfare case {case.case_number}",
        f"{case.member.full_name} requested assistance at {case.church.name}.",
        category="INFO",
        action_url=url,
        event_key=f"welfare.pending.{case.pk}",
    )
    return recipients


def notify_welfare_case_resolved(case, *, approved):
    maker = case.created_by
    if not maker or not maker.is_active:
        return None
    verb = "approved" if approved else "rejected"
    url = reverse("remittance:welfare_case_detail", args=[case.pk])
    return notify_user(
        maker,
        f"Welfare case {verb}",
        f"{case.case_number} was {verb}.",
        category="INFO",
        action_url=url,
        event_key=f"welfare.{verb}.{case.pk}",
    )
