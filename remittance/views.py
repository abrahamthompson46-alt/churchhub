"""Remittance policy and welfare views."""

from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from church_system.church_scope import get_active_church, require_church
from church_system.flash import flash_exception, flash_success
from reports.exporters import export_table_csv, export_table_excel, export_table_pdf
from permissions.checks import (
    can_approve_welfare,
    can_disburse_welfare,
    can_export_reports_csv,
    can_export_reports_excel,
    can_export_reports_pdf,
    can_manage_finances,
    can_manage_remittance_policy,
    can_manage_settlements,
    can_manage_welfare_cases,
    can_post_settlements,
    can_view_remittance,
    can_view_welfare,
)
from sitecontrol.checks import require_feature
from remittance import repositories as repo
from remittance import selectors
from remittance.forms import (
    RemittancePolicyForm,
    HierarchySettlementDraftForm,
    SettlementDraftForm,
    WelfareApproveForm,
    WelfareCaseAttachmentForm,
    WelfareCaseForm,
    WelfareContributionForm,
    WelfareDisburseForm,
    WelfareRejectForm,
    WelfareReviewForm,
)
from remittance.models import RemittancePolicy
from remittance.services import (
    RemittancePolicyError,
    approve_welfare_case,
    create_settlement_draft,
    create_welfare_case,
    disburse_welfare_case,
    ensure_hierarchy_settlement_policies,
    get_fund_balances,
    get_unit_choices,
    post_settlement_batch,
    reject_welfare_case,
    resolve_unit_label,
    save_remittance_policy,
    unit_in_user_scope,
)
from remittance.settlement_desk import (
    draftable_hierarchy_from_units,
    list_settlement_desks,
    resolve_settlement_desk,
    user_can_access_settlement_batch,
    user_has_hierarchy_settlement_desk,
)
from permissions.scoping import get_manageable_churches
from remittance.welfare_services import (
    cancel_welfare_case,
    build_member_welfare_statement,
    can_view_member_welfare,
    church_welfare_dashboard,
    member_welfare_cases,
    member_welfare_contributions,
    member_welfare_summary,
    record_manual_welfare_contribution,
    send_welfare_case_to_review,
    welfare_module_enabled,
    welfare_year_choices,
)


def _policy_required(view_func):
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not can_manage_remittance_policy(request.user):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)
    return _wrapped


def _policy_index_url(data) -> str:
    query = urlencode(
        {
            "unit_type": data.get("unit_type") or "",
            "unit_id": str(data.get("unit_id") or ""),
        }
    )
    return f"{reverse('remittance:index')}?{query}"


def _can_mutate_settlements(user):
    return (
        can_manage_finances(user)
        or can_manage_settlements(user)
        or can_manage_remittance_policy(user)
    )


def _can_view_settlements(user):
    return _can_mutate_settlements(user) or can_view_remittance(user)


def _finance_or_policy(view_func):
    @login_required
    @require_feature("remittance")
    def _wrapped(request, *args, **kwargs):
        if not _can_mutate_settlements(request.user):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)
    return _wrapped


def _settlement_access(view_func):
    """Settlements page: church treasury or hierarchy settlement permission."""

    @login_required
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if request.method == "GET":
            if not _can_view_settlements(user):
                raise PermissionDenied
        elif not _can_mutate_settlements(user):
            raise PermissionDenied
        church = get_active_church(request)
        if church is None and not user_has_hierarchy_settlement_desk(user, church=church):
            raise PermissionDenied(
                "No church context is available. Select a church or contact your administrator."
            )
        return view_func(request, *args, **kwargs)

    return _wrapped


@_finance_or_policy
def policy_index(request):
    church = require_church(request)
    unit_type = request.GET.get("unit_type", "CHURCH")
    unit_id = request.GET.get("unit_id", str(church.pk))

    if unit_type == "CHURCH":
        unit_id = str(church.pk)

    unit_choices = get_unit_choices(unit_type, church=church, user=request.user)
    allowed_ids = {choice_id for choice_id, _label in unit_choices}
    if unit_id and str(unit_id) not in allowed_ids:
        from remittance.services import log_remittance_scope_violation

        log_remittance_scope_violation(
            request.user,
            unit_type,
            unit_id,
            reason="policy_index rejected out-of-scope unit picker value",
            church=church,
        )
        unit_id = next(iter(allowed_ids), str(church.pk) if unit_type == "CHURCH" else "")

    policies = selectors.policies_for_unit(unit_type, unit_id)

    fund_balances = get_fund_balances(church) if unit_type == "CHURCH" else []

    return render(request, "remittance/index.html", {
        "policies": policies,
        "fund_balances": fund_balances,
        "unit_type": unit_type,
        "unit_id": unit_id,
        "unit_label": resolve_unit_label(unit_type, unit_id) if unit_id else "",
        "unit_type_choices": RemittancePolicy.UNIT_TYPES,
        "unit_choices": unit_choices,
        "can_edit": can_manage_remittance_policy(request.user),
        "active_church": church,
        "can_manage_settlements": can_manage_settlements(request.user),
        "can_manage_finances": can_manage_finances(request.user),
        "can_manage_remittance_policy": can_manage_remittance_policy(request.user),
        "can_view_welfare": can_view_welfare(request.user),
        "can_manage_welfare_cases": can_manage_welfare_cases(request.user),
    })


@_policy_required
def policy_create(request):
    church = get_active_church(request)
    initial = {
        "unit_type": request.GET.get("unit_type", "CHURCH"),
        "unit_id": request.GET.get("unit_id", str(church.pk) if church else ""),
        "is_active": True,
    }
    form = RemittancePolicyForm(request.POST or None, initial=initial, church=church, user=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            save_remittance_policy(request.POST, request.user, church=church)
            flash_success(request, "Remittance policy saved.")
            return redirect(_policy_index_url(form.cleaned_data))
        except RemittancePolicyError as exc:
            flash_exception(request, exc)
    return render(request, "remittance/policy_form.html", {
        "form": form,
        "title": "Add Remittance Policy",
    })


@_policy_required
def policy_edit(request, pk):
    church = get_active_church(request)
    policy = selectors.get_policy_for_user(request, pk)
    form = RemittancePolicyForm(request.POST or None, instance=policy, church=church, user=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            save_remittance_policy(request.POST, request.user, policy=policy, church=church)
            flash_success(request, "Remittance policy updated.")
            return redirect(
                _policy_index_url(
                    {
                        "unit_type": policy.unit_type,
                        "unit_id": policy.unit_id,
                    }
                )
            )
        except RemittancePolicyError as exc:
            flash_exception(request, exc)
    return render(request, "remittance/policy_form.html", {
        "form": form,
        "title": "Edit Remittance Policy",
        "object": policy,
    })


@_settlement_access
def settlement_list(request):
    church = get_active_church(request)
    inbound_focus = (request.GET.get("inbound") or "").strip()
    focus_receipt = None
    if inbound_focus:
        from django.core.exceptions import ValidationError
        from django.http import Http404

        try:
            focus_receipt = selectors.get_inbound_receipt_for_user(
                request.user, inbound_focus, church=church
            )
        except (Http404, ValidationError):
            inbound_focus = ""
            focus_receipt = None

    desk = resolve_settlement_desk(request.user, request, church=church)
    if focus_receipt:
        for candidate in list_settlement_desks(request.user, church=church):
            if (
                candidate.unit_type == focus_receipt.recipient_unit_type
                and str(candidate.unit_id) == str(focus_receipt.recipient_unit_id)
            ):
                desk = candidate
                break
    hierarchy_mode = desk is not None and (
        can_manage_settlements(request.user)
        or infer_scope_above_church(request.user)
    )

    if church and not hierarchy_mode:
        from sitecontrol.services import church_has_feature

        if not church_has_feature(church, "remittance"):
            raise PermissionDenied

    if church:
        ensure_hierarchy_settlement_policies(church, user=request.user)

    tab = (request.GET.get("tab") or "all").lower()
    if tab not in ("incoming", "outgoing", "churches", "all", "local"):
        tab = "all"
    status_filter = (request.GET.get("status") or "").upper() or None
    if status_filter and status_filter not in ("DRAFT", "POSTED", "VOID"):
        status_filter = None
    offering_filter = (request.GET.get("offering") or "").upper() or None
    from remittance.cross_path import parse_settlement_month, settlement_month_bounds

    period_month = (request.GET.get("period_month") or "").strip()
    period_from = period_to = None
    if period_month:
        try:
            period_from, period_to = settlement_month_bounds(
                parse_settlement_month(period_month)
            )
        except ValueError:
            period_month = ""
    if not period_from:
        period_from = _parse_filter_date(request.GET.get("period_from"))
        period_to = _parse_filter_date(request.GET.get("period_to"))
        if period_from and period_to and period_to < period_from:
            period_from, period_to = period_to, period_from

    manageable_ids = list(
        get_manageable_churches(request.user).values_list("pk", flat=True)
    )

    batches = []
    incoming_rows = []
    pending_inbound_rows = []
    desk_summary = None
    desk_choices = []
    show_local_church = bool(church) and can_manage_finances(request.user)

    if hierarchy_mode and desk:
        desk_choices = [
            (d.unit_type, str(d.unit_id), d.label)
            for d in list_settlement_desks(request.user, church=church)
        ]
        if tab == "local" and show_local_church:
            batches = list(
                selectors.settlements_for_church(
                    church,
                    period_start=period_from,
                    period_end=period_to,
                )
            )
            tab = "local"
        else:
            if tab == "local":
                tab = "all"
            batches = list(
                selectors.settlement_desk_batches(
                    desk_type=desk.unit_type,
                    desk_id=desk.unit_id,
                    church_ids=manageable_ids,
                    tab=tab,
                    status=status_filter,
                    offering_type=offering_filter,
                    period_start=period_from,
                    period_end=period_to,
                )
            )
        incoming_batches = selectors.settlements_incoming_to_unit(
            desk.unit_type,
            desk.unit_id,
            limit=50,
            status="POSTED",
            offering_type=offering_filter,
        )
        incoming_rows = [
            {
                "batch": batch,
                "from_label": resolve_unit_label(batch.from_unit_type, batch.from_unit_id),
            }
            for batch in incoming_batches
        ]
        desk_summary = selectors.settlement_desk_summary(
            desk.unit_type, desk.unit_id, manageable_ids
        )
        from remittance.inbound_receipt import (
            can_confirm_inbound_receipt,
            can_dispute_inbound_receipt,
            inbound_receipt_maker_id,
            inbound_receipt_source_label,
        )

        for receipt in selectors.pending_inbound_receipts_for_unit(
            desk.unit_type, desk.unit_id
        ):
            maker_id = inbound_receipt_maker_id(receipt)
            pending_inbound_rows.append(
                {
                    "receipt": receipt,
                    "from_label": inbound_receipt_source_label(receipt),
                    "can_confirm": can_confirm_inbound_receipt(request.user, receipt),
                    "can_dispute": can_dispute_inbound_receipt(request.user, receipt),
                    "viewer_is_maker": bool(
                        maker_id and request.user.pk == maker_id
                    ),
                }
            )
    elif church:
        batches = list(
            selectors.settlements_for_church(
                church,
                period_start=period_from,
                period_end=period_to,
            )
        )
        incoming_batches = (
            selectors.settlements_incoming_to_unit(
                "DISTRICT", church.district_id
            )
            if church.district_id
            else []
        )
        incoming_rows = [
            {
                "batch": batch,
                "from_label": resolve_unit_label(batch.from_unit_type, batch.from_unit_id),
            }
            for batch in incoming_batches
        ]
        tab = "local"
    else:
        raise PermissionDenied

    from dashboard.services import _church_finance_as_of
    from remittance.cross_path import (
        bank_remit_blocked_months,
        default_church_settlement_period,
        month_end,
        month_start,
    )

    as_of = _church_finance_as_of(church) if church else timezone.localdate()
    if church:
        draft_start, draft_end = default_church_settlement_period(church, as_of)
    else:
        draft_start, draft_end = settlement_month_bounds(month_start(as_of))
    period_defaults = {
        "settlement_month": draft_start.strftime("%Y-%m"),
    }
    draft_blocked_months = []
    if church:
        horizon_start = month_start(as_of.replace(year=as_of.year - 1))
        horizon_end = month_end(as_of)
        draft_blocked_months = [
            m.strftime("%B %Y")
            for m in bank_remit_blocked_months(church, horizon_start, horizon_end)
        ]
    draft_from_units = (
        draftable_hierarchy_from_units(request.user, desk, church=church)
        if hierarchy_mode and desk
        else []
    )
    hierarchy_initial = dict(period_defaults)
    if draft_from_units:
        hierarchy_initial["from_unit"] = f"{draft_from_units[0][0]}:{draft_from_units[0][1]}"
    draft_form = SettlementDraftForm(
        request.POST or None,
        church=church,
        initial=period_defaults,
    )
    hierarchy_draft_form = HierarchySettlementDraftForm(
        request.POST or None,
        user=request.user,
        church=church,
        desk_choices=draft_from_units,
        initial=hierarchy_initial,
    )

    can_create_church = bool(church) and can_manage_finances(request.user)
    can_create_hierarchy = hierarchy_mode and can_manage_settlements(request.user)

    if request.method == "POST" and request.POST.get("action") == "create_draft":
        if request.POST.get("draft_scope") == "hierarchy":
            if not can_create_hierarchy:
                raise PermissionDenied
            hierarchy_draft_form = HierarchySettlementDraftForm(
                request.POST,
                user=request.user,
                church=church,
                desk_choices=draft_from_units,
            )
            if hierarchy_draft_form.is_valid():
                from_type, from_id = hierarchy_draft_form.cleaned_data["from_unit"]
                if not unit_in_user_scope(
                    request.user, from_type, from_id, church=church
                ):
                    raise PermissionDenied
                try:
                    create_settlement_draft(
                        from_unit_type=from_type,
                        from_unit_id=from_id,
                        offering_type=hierarchy_draft_form.cleaned_data["offering_type"],
                        period_start=hierarchy_draft_form.cleaned_data["period_start"],
                        period_end=hierarchy_draft_form.cleaned_data["period_end"],
                        user=request.user,
                        church=church,
                    )
                    flash_success(request, "Hierarchy settlement draft created.")
                    return redirect(_settlements_redirect(desk, tab))
                except RemittancePolicyError as exc:
                    flash_exception(request, exc)
            else:
                flash_exception(
                    request,
                    hierarchy_draft_form.errors.as_text()
                    or "Could not create hierarchy draft.",
                )
        else:
            if not can_create_church or not church:
                raise PermissionDenied
            draft_form = SettlementDraftForm(request.POST, church=church)
            if draft_form.is_valid():
                try:
                    create_settlement_draft(
                        from_unit_type="CHURCH",
                        from_unit_id=church.pk,
                        offering_type=draft_form.cleaned_data["offering_type"],
                        period_start=draft_form.cleaned_data["period_start"],
                        period_end=draft_form.cleaned_data["period_end"],
                        user=request.user,
                        church=church,
                    )
                    flash_success(request, "Settlement draft created.")
                    return redirect(_settlements_redirect(desk, tab="local"))
                except RemittancePolicyError as exc:
                    flash_exception(request, exc)
            else:
                flash_exception(
                    request,
                    draft_form.errors.as_text() or "Could not create church draft.",
                )

    batch_rows = [
        {
            "batch": batch,
            "from_label": resolve_unit_label(batch.from_unit_type, batch.from_unit_id),
            "to_label": resolve_unit_label(batch.to_unit_type, batch.to_unit_id),
            "can_post": _batch_can_post(request.user, batch, church),
        }
        for batch in batches
    ]
    show_post_actions = can_create_church or any(row["can_post"] for row in batch_rows)

    return render(request, "remittance/settlements.html", {
        "batches": batches,
        "batch_rows": batch_rows,
        "incoming_batches": incoming_rows and [r["batch"] for r in incoming_rows] or [],
        "incoming_rows": incoming_rows,
        "pending_inbound_rows": pending_inbound_rows,
        "show_incoming": request.GET.get("incoming") == "1"
        or bool(incoming_rows)
        or bool(pending_inbound_rows),
        "active_church": church,
        "can_edit": can_create_church,
        "show_post_actions": show_post_actions,
        "can_hierarchy_edit": can_create_hierarchy,
        "draft_form": draft_form,
        "hierarchy_draft_form": hierarchy_draft_form,
        "hierarchy_draft_units": draft_from_units,
        "hierarchy_mode": hierarchy_mode,
        "desk": desk,
        "desk_choices": desk_choices,
        "desk_summary": desk_summary,
        "tab": tab,
        "status_filter": status_filter or "",
        "offering_filter": offering_filter or "",
        "show_local_church": show_local_church,
        "can_manage_remittance_policy": can_manage_remittance_policy(request.user),
        "pack_month": period_defaults["settlement_month"],
        "pack_start": draft_start,
        "pack_end": draft_end,
        "period_month": period_month
        or (period_from.strftime("%Y-%m") if period_from else ""),
        "period_from": period_from,
        "period_to": period_to,
        "draft_blocked_months": draft_blocked_months,
        "focus_inbound_id": inbound_focus,
    })


def _parse_filter_date(value):
    if not value:
        return None
    from datetime import datetime

    try:
        return datetime.strptime(value.strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _assert_pack_export(user, export_fmt):
    checkers = {
        "csv": can_export_reports_csv,
        "excel": can_export_reports_excel,
        "pdf": can_export_reports_pdf,
    }
    checker = checkers.get(export_fmt)
    if checker and not checker(user):
        raise PermissionDenied


@_settlement_access
def settlement_period_pack(request):
    church = get_active_church(request)
    desk = resolve_settlement_desk(request.user, request, church=church)
    hierarchy_mode = desk is not None and (
        can_manage_settlements(request.user)
        or infer_scope_above_church(request.user)
    )
    if church and not hierarchy_mode:
        from sitecontrol.services import church_has_feature

        if not church_has_feature(church, "remittance"):
            raise PermissionDenied

    from dashboard.services import _church_finance_as_of
    from remittance.cross_path import (
        default_church_settlement_period,
        parse_settlement_month,
        settlement_month_bounds,
    )
    from remittance.period_pack import build_settlement_period_pack, parse_pack_date

    today = _church_finance_as_of(church) if church else timezone.localdate()
    if church:
        start, end = default_church_settlement_period(church, today)
    else:
        start, end = settlement_month_bounds(today.replace(day=1))
    month_raw = (request.GET.get("month") or "").strip()
    if month_raw:
        try:
            start, end = settlement_month_bounds(parse_settlement_month(month_raw))
        except ValueError:
            pass
    elif request.GET.get("start") or request.GET.get("end"):
        start = parse_pack_date(request.GET.get("start"), start)
        end = parse_pack_date(request.GET.get("end"), end)
        if end < start:
            start, end = end, start
    offering = (request.GET.get("offering") or "").upper() or None
    if offering not in ("TITHE", "COMBINED"):
        offering = None

    church_qs = get_manageable_churches(request.user).select_related(
        "district__zone__conference__union__general_conference"
    )
    if hierarchy_mode and desk:
        churches = list(church_qs)
        pack_desk = desk
    elif church:
        churches = list(church_qs.filter(pk=church.pk))
        pack_desk = None
    else:
        raise PermissionDenied

    data = build_settlement_period_pack(
        start=start,
        end=end,
        churches=churches,
        offering_type=offering,
        desk=pack_desk,
    )
    data["period_label"] = start.strftime("%B %Y")
    export_fmt = request.GET.get("export")
    params = {
        "month": start.strftime("%Y-%m"),
        "offering": offering or "",
        "desk": f"{desk.unit_type}:{desk.unit_id}" if desk else "",
    }
    if export_fmt in ("csv", "excel", "pdf"):
        _assert_pack_export(request.user, export_fmt)
        from reports.services import audit_export

        audit_export(
            user=request.user,
            report_key="settlement_register",
            export_format=export_fmt,
            row_count=len(data.get("rows") or []),
            church=church,
            params=params,
        )
        slug = f"settlement-register-{start}-to-{end}"
        subtitle = f"{start} to {end}"
        if export_fmt == "csv":
            return export_table_csv(data["headers"], data["rows"], f"{slug}.csv")
        if export_fmt == "excel":
            return export_table_excel(
                data["headers"], data["rows"], f"{slug}.xlsx", data["title"]
            )
        return export_table_pdf(
            data["headers"], data["rows"], data["title"], subtitle, f"{slug}.pdf"
        )

    from reports.models import ReportAccessAuditLog
    from reports.services import log_report_access

    log_report_access(
        user=request.user,
        report_key="settlement_register",
        action=ReportAccessAuditLog.ACTION_RUN,
        params=params,
        row_count=len(data.get("rows") or []),
        church=church,
    )
    export_query = request.GET.copy()
    export_links = {}
    for fmt in ("csv", "excel", "pdf"):
        export_query["export"] = fmt
        export_links[fmt] = f"?{export_query.urlencode()}"
    return render(request, "remittance/settlement_pack.html", {
        "data": data,
        "pack_month": start.strftime("%Y-%m"),
        "start": start,
        "end": end,
        "offering": offering or "",
        "desk": desk,
        "hierarchy_mode": hierarchy_mode,
        "export_links": export_links,
    })


def infer_scope_above_church(user):
    from permissions.org_scope import OrgScopeLevel, infer_scope_level

    return infer_scope_level(user) != OrgScopeLevel.CHURCH


def _settlements_redirect(desk, tab="all", *, receipt=None):
    from django.urls import reverse
    from remittance.inbound_receipt import inbound_confirm_settlements_url

    if receipt is not None:
        return inbound_confirm_settlements_url(receipt=receipt)
    url = reverse("remittance:settlements")
    params = []
    if desk:
        params.append(f"desk={desk.unit_type}:{desk.unit_id}")
    if tab and tab != "all":
        params.append(f"tab={tab}")
    if params:
        return f"{url}?{'&'.join(params)}"
    return url


def _batch_can_post(user, batch, church):
    if batch.status != "DRAFT":
        return False
    if batch.from_unit_type == "CHURCH":
        if not can_manage_finances(user) or not church:
            return False
        return str(batch.from_unit_id) == str(church.pk)
    from remittance.hierarchy_posting import HIERARCHY_POST_PAIRS

    if (batch.from_unit_type, batch.to_unit_type) in HIERARCHY_POST_PAIRS:
        if not can_post_settlements(user):
            return False
        return user_can_access_settlement_batch(user, batch, church=church)
    return False


@_settlement_access
def settlement_post(request, pk):
    church = get_active_church(request)
    batch = selectors.get_settlement_for_user(request, pk)
    if batch.from_unit_type == "CHURCH":
        if not can_manage_finances(request.user):
            raise PermissionDenied
        if church and str(batch.from_unit_id) != str(church.pk):
            manageable = {
                str(c)
                for c in get_manageable_churches(request.user).values_list("pk", flat=True)
            }
            if str(batch.from_unit_id) not in manageable:
                raise PermissionDenied
            church = selectors.church_by_pk(batch.from_unit_id)
    elif batch.from_unit_type != "CHURCH":
        if not can_post_settlements(request.user):
            raise PermissionDenied
        if not _batch_can_post(request.user, batch, church):
            raise PermissionDenied
    if request.method == "POST":
        try:
            posted = post_settlement_batch(batch, request.user)
            flash_success(request, "Settlement batch posted.")
            warn = getattr(posted, "_inbound_gate_warning", None)
            if warn:
                from church_system.flash import flash_warning

                flash_warning(request, warn, title="Confirm gate off")
        except RemittancePolicyError as exc:
            flash_exception(request, exc)
    desk = resolve_settlement_desk(request.user, request, church=church)
    return redirect(_settlements_redirect(desk))


@_settlement_access
def inbound_receipt_confirm(request, pk):
    from remittance.inbound_receipt import confirm_inbound_receipt

    church = get_active_church(request)
    if request.method != "POST":
        raise PermissionDenied
    if not can_post_settlements(request.user):
        raise PermissionDenied
    receipt = selectors.get_inbound_receipt_for_user(request.user, pk, church=church)
    try:
        confirm_inbound_receipt(
            receipt,
            request.user,
            notes=request.POST.get("notes", ""),
        )
        flash_success(request, "Remittance receipt confirmed.")
    except RemittancePolicyError as exc:
        flash_exception(request, exc)
    from remittance.inbound_receipt import inbound_confirm_settlements_url

    return redirect(inbound_confirm_settlements_url(request.user, church=church))


@_settlement_access
def inbound_receipt_dispute(request, pk):
    from remittance.inbound_receipt import dispute_inbound_receipt

    church = get_active_church(request)
    if request.method != "POST":
        raise PermissionDenied
    if not can_post_settlements(request.user):
        raise PermissionDenied
    receipt = selectors.get_inbound_receipt_for_user(request.user, pk, church=church)
    try:
        dispute_inbound_receipt(
            receipt,
            request.user,
            reason=request.POST.get("reason", ""),
        )
        flash_success(request, "Remittance marked as rejected — church will be notified to resolve.")
    except RemittancePolicyError as exc:
        flash_exception(request, exc)
    from remittance.inbound_receipt import inbound_confirm_settlements_url

    return redirect(inbound_confirm_settlements_url(request.user, church=church))


@_finance_or_policy
def welfare_index(request):
    church = require_church(request)
    try:
        year = int(request.GET.get("year") or timezone.now().year)
    except (TypeError, ValueError):
        year = timezone.now().year
    dashboard = church_welfare_dashboard(church, year=year)

    contributions = selectors.welfare_contributions_for_year(church, year)
    cases = selectors.welfare_cases_for_year(church, year)
    case_form = WelfareCaseForm(church=church)
    contribution_form = WelfareContributionForm(church=church)
    welfare_form = (request.GET.get("form") or "contrib").lower()
    if welfare_form not in ("assist", "contrib"):
        welfare_form = "contrib"

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create_case":
            if not can_manage_welfare_cases(request.user):
                raise PermissionDenied
            welfare_form = "assist"
            case_form = WelfareCaseForm(request.POST, church=church)
            if case_form.is_valid():
                case = create_welfare_case(
                    church=church,
                    member=case_form.cleaned_data["member_obj"],
                    amount_requested=case_form.cleaned_data["amount_requested"],
                    reason=case_form.cleaned_data["reason"],
                    user=request.user,
                    assistance_type=case_form.cleaned_data["assistance_type"],
                    priority=case_form.cleaned_data["priority"],
                )
                flash_success(request, f"Case {case.case_number} submitted.")
                return redirect("remittance:welfare")
        elif action == "record_contribution":
            if not can_manage_welfare_cases(request.user):
                raise PermissionDenied
            welfare_form = "contrib"
            contribution_form = WelfareContributionForm(request.POST, church=church)
            if contribution_form.is_valid():
                try:
                    record_manual_welfare_contribution(
                        church=church,
                        member=contribution_form.cleaned_data["member_obj"],
                        amount=contribution_form.cleaned_data["amount"],
                        user=request.user,
                        contribution_date=contribution_form.cleaned_data["contribution_date"],
                        notes=contribution_form.cleaned_data.get("notes", ""),
                        payment_account_type=contribution_form.cleaned_data["payment_account_type"],
                    )
                    flash_success(request, "Welfare contribution recorded.")
                    return redirect("remittance:welfare")
                except (RemittancePolicyError, ValueError) as exc:
                    flash_exception(request, exc)

    return render(request, "remittance/welfare.html", {
        "contributions": contributions,
        "cases": cases,
        "dashboard": dashboard,
        "year": year,
        "year_choices": welfare_year_choices(),
        "active_church": church,
        "case_form": case_form,
        "contribution_form": contribution_form,
        "welfare_form": welfare_form,
        "can_manage": can_manage_welfare_cases(request.user),
        "can_approve": can_approve_welfare(request.user),
    })


@_finance_or_policy
def welfare_case_detail(request, pk):
    church = require_church(request)
    case = selectors.welfare_case_for_church(church, pk, detail=True)
    attachment_form = WelfareCaseAttachmentForm()
    ledger_entries = selectors.welfare_case_ledger_entries(case)

    if request.method == "POST" and request.POST.get("action") == "upload_attachment":
        if not can_manage_welfare_cases(request.user):
            raise PermissionDenied
        attachment_form = WelfareCaseAttachmentForm(request.POST, request.FILES)
        if attachment_form.is_valid():
            repo.create_case_attachment(
                case=case,
                label=attachment_form.cleaned_data.get("label", ""),
                file=attachment_form.cleaned_data["file"],
                uploaded_by=request.user,
            )
            flash_success(request, "Attachment uploaded.")
            return redirect("remittance:welfare_case_detail", pk=case.pk)

    return render(request, "remittance/welfare_case_detail.html", {
        "case": case,
        "ledger_entries": ledger_entries,
        "attachments": selectors.welfare_case_attachments(case),
        "attachment_form": attachment_form,
        "can_manage": can_manage_welfare_cases(request.user),
        "can_approve": can_approve_welfare(request.user),
        "active_church": church,
    })


@_finance_or_policy
def welfare_case_action(request, pk):
    church = require_church(request)
    case = selectors.welfare_case_for_church(church, pk)
    action = request.POST.get("action")

    try:
        if action == "review":
            if not can_manage_welfare_cases(request.user):
                raise PermissionDenied
            form = WelfareReviewForm(request.POST)
            if form.is_valid():
                send_welfare_case_to_review(case, request.user, review_notes=form.cleaned_data.get("review_notes", ""))
                flash_success(request, "Case sent for review.")
        elif action == "approve":
            if not can_approve_welfare(request.user):
                raise PermissionDenied
            form = WelfareApproveForm(request.POST)
            if form.is_valid():
                approve_welfare_case(case, request.user, amount_approved=form.cleaned_data.get("amount_approved"))
                flash_success(request, "Welfare case approved.")
        elif action == "reject":
            if not can_approve_welfare(request.user):
                raise PermissionDenied
            form = WelfareRejectForm(request.POST)
            if form.is_valid():
                reject_welfare_case(case, request.user, rejection_reason=form.cleaned_data.get("rejection_reason", ""))
                flash_success(request, "Welfare case rejected.")
        elif action == "cancel":
            if not can_manage_welfare_cases(request.user):
                raise PermissionDenied
            cancel_welfare_case(case, request.user)
            flash_success(request, "Welfare case cancelled.")
        elif action == "disburse":
            if not can_disburse_welfare(request.user):
                raise PermissionDenied
            form = WelfareDisburseForm(request.POST)
            if form.is_valid():
                disburse_welfare_case(
                    case,
                    request.user,
                    payment_account_type=form.cleaned_data["payment_account_type"],
                )
                flash_success(request, "Welfare assistance disbursed.")
    except RemittancePolicyError as exc:
        flash_exception(request, exc)

    next_url = request.POST.get("next") or request.GET.get("next")
    from dashboard.utils import safe_internal_redirect

    safe_next = safe_internal_redirect(next_url, None)
    if safe_next:
        return redirect(safe_next)
    return redirect("remittance:welfare_case_detail", pk=case.pk)


@login_required
def member_welfare_statement(request, member_id):
    member = selectors.member_for_request(request, member_id)
    if not welfare_module_enabled(member.church, request.user):
        raise PermissionDenied
    if not can_view_member_welfare(request.user, member):
        raise PermissionDenied

    from datetime import datetime

    start_date = end_date = None
    start_raw = request.GET.get("start_date", "").strip()
    end_raw = request.GET.get("end_date", "").strip()
    try:
        if start_raw:
            start_date = datetime.strptime(start_raw, "%Y-%m-%d").date()
        if end_raw:
            end_date = datetime.strptime(end_raw, "%Y-%m-%d").date()
    except ValueError:
        start_date = end_date = None

    year = request.GET.get("year")
    if year and not start_date and not end_date:
        year = int(year)
    else:
        year = None

    statement = build_member_welfare_statement(member, start_date=start_date, end_date=end_date)
    summary = member_welfare_summary(member, year=year, start_date=start_date, end_date=end_date)
    cases = member_welfare_cases(member)
    contributions = member_welfare_contributions(member, year=year)

    export_fmt = request.GET.get("export")
    if export_fmt in ("csv", "excel", "pdf"):
        headers = ["Date", "Type", "Reference", "Description", "In", "Out", "Balance"]
        rows = []
        if statement["opening_balance"]:
            rows.append(["", "Opening", "", "Balance brought forward", "", "", statement["opening_balance"]])
        for row in statement["rows"]:
            rows.append([
                row["date"],
                row["type"],
                row["reference"],
                row["description"],
                row["in_amount"] or "",
                row["out_amount"] or "",
                row["balance"],
            ])
        slug = f"welfare-{member.pk}"
        if start_date:
            slug += f"-{start_date}"
        title = f"Welfare Statement — {member.full_name}"
        from reports.services import audit_export

        audit_export(
            user=request.user,
            report_key="welfare_statement",
            export_format=export_fmt,
            row_count=len(rows),
            church=member.church,
            params={
                "member_id": str(member.pk),
                "start_date": str(start_date) if start_date else "",
                "end_date": str(end_date) if end_date else "",
            },
        )
        if export_fmt == "csv":
            return export_table_csv(headers, rows, f"{slug}.csv")
        if export_fmt == "excel":
            return export_table_excel(headers, rows, f"{slug}.xlsx", "Welfare Statement")
        return export_table_pdf(headers, rows, "Welfare Statement", member.full_name, f"{slug}.pdf")

    return render(request, "remittance/member_welfare.html", {
        "member": member,
        "year": year,
        "start_date": start_date,
        "end_date": end_date,
        "year_choices": welfare_year_choices(),
        "summary": summary,
        "statement": statement,
        "cases": cases,
        "contributions": contributions,
        "breadcrumbs": [
            {"label": "Welfare", "url": "/remittance/welfare/"},
            {"label": member.full_name},
        ],
    })
