from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from church_system.church_scope import require_church
from church_system.flash import flash_exception, flash_success
from permissions.checks import any_permission_required, can_approve_budgets, can_lock_budgets
from reports.exporters import export_table_csv, export_table_excel, export_table_pdf
from sitecontrol.checks import require_feature

from .forms import BudgetCloneForm, BudgetFilterForm, BudgetForm
from .services import (
    BudgetServiceError,
    apply_budget_scope,
    attach_forecast,
    income_rolling_map_for_rows,
    year_progress_percent,
    available_budget_levels,
    budget_kpis,
    budget_summary,
    budgets_for_scope,
    clone_budgets,
    delete_budget,
    export_budget_table,
    get_editable_budget,
    resolve_budget_scope,
    save_budget,
)
from .workflow import (
    BudgetWorkflowError,
    approve_plan,
    control_plan_for_scope,
    ensure_draft_plan,
    get_plan_for_user,
    lock_plan,
    open_amendment,
    reject_plan,
    submit_plan,
    unlock_plan,
    working_plan_for_scope,
)


def budget_view_required(view_func):
    """View budgets (+ feature gate). Legacy manage_finances still works via implies."""

    @login_required
    @require_feature("budgets")
    @any_permission_required("view_budgets", "manage_budgets", "manage_finances")
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        return view_func(request, *args, **kwargs)

    return _wrapped


def budget_manage_required(view_func):
    """Create/edit/delete budgets (+ feature gate)."""

    @login_required
    @require_feature("budgets")
    @any_permission_required("manage_budgets", "manage_finances")
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        return view_func(request, *args, **kwargs)

    return _wrapped


def _list_redirect(year, level):
    return f"{reverse('budgets:list')}?year={year}&level={level}"


@budget_view_required
def budget_list(request):
    try:
        level = request.GET.get("level", "CHURCH").upper()
        scope = resolve_budget_scope(request, level=level)
    except BudgetServiceError as exc:
        raise PermissionDenied(str(exc)) from exc

    church = scope["church"]
    year = int(request.GET.get("year", timezone.now().year))
    form = BudgetFilterForm(request.GET or {"year": year, "level": level})

    control_plan = control_plan_for_scope(
        level=level,
        year=year,
        church=scope["church"],
        district=scope["district"],
        conference=scope["conference"],
    )
    working_plan = working_plan_for_scope(
        level=level,
        year=year,
        church=scope["church"],
        district=scope["district"],
        conference=scope["conference"],
    )
    view_mode = (request.GET.get("view") or "working").lower()
    if view_mode == "adopted" and control_plan:
        display_plan = control_plan
    else:
        display_plan = working_plan

    kpi_plan = control_plan or display_plan
    rows = budget_summary(
        church=scope["church"],
        year=year,
        level=level,
        district=scope["district"],
        conference=scope["conference"],
        plan=display_plan,
    )
    rolling = income_rolling_map_for_rows(
        rows,
        year,
        level,
        church=scope["church"],
        district=scope["district"],
        conference=scope["conference"],
    )
    rows = attach_forecast(rows, year, income_rolling_map=rolling)
    kpi_rows = budget_summary(
        church=scope["church"],
        year=year,
        level=level,
        district=scope["district"],
        conference=scope["conference"],
        plan=kpi_plan,
    )
    kpis = budget_kpis(kpi_rows)
    budgets = budgets_for_scope(
        church=scope["church"],
        year=year,
        level=level,
        district=scope["district"],
        conference=scope["conference"],
        plan=display_plan,
    )

    export_fmt = request.GET.get("export", "")
    if export_fmt in ("csv", "excel", "pdf"):
        from permissions.checks import can_export_budgets, can_manage_finances

        if not (can_export_budgets(request.user) or can_manage_finances(request.user)):
            raise PermissionDenied
        payload = export_budget_table(rows, year, scope["scope_label"])
        slug = f"budget-{level.lower()}-{year}"
        from reports.services import audit_export

        audit_export(
            user=request.user,
            report_key="budget_summary",
            export_format=export_fmt,
            row_count=len(payload["rows"]),
            church=church,
            params={"year": year, "level": level, "scope": scope["scope_label"]},
        )
        if export_fmt == "csv":
            return export_table_csv(payload["headers"], payload["rows"], f"{slug}.csv")
        if export_fmt == "excel":
            return export_table_excel(payload["headers"], payload["rows"], f"{slug}.xlsx", payload["title"])
        return export_table_pdf(
            payload["headers"],
            payload["rows"],
            payload["title"],
            payload["subtitle"],
            f"{slug}.pdf",
        )

    clone_form = BudgetCloneForm(initial={"source_year": year, "target_year": year + 1})

    return render(request, "budgets/list.html", {
        "budgets": budgets,
        "rows": rows,
        "kpis": kpis,
        "year": year,
        "level": level,
        "form": form,
        "clone_form": clone_form,
        "church": church,
        "scope_label": scope["scope_label"],
        "create_url": f"{reverse('budgets:create')}?level={level}",
        "level_tabs": available_budget_levels(request.user, church) if church else [("CHURCH", "Church")],
        "budget_plan": display_plan,
        "control_plan": control_plan,
        "plan_controls_adopted": bool(control_plan),
        "view_mode": view_mode,
        "forecast_progress_pct": year_progress_percent(year),
    })


@budget_manage_required
def budget_create(request):
    try:
        level = request.GET.get("level", "CHURCH").upper()
        scope = resolve_budget_scope(request, level=level)
    except BudgetServiceError as exc:
        raise PermissionDenied(str(exc)) from exc

    church = require_church(request)
    try:
        draft_plan = ensure_draft_plan(
            level=level,
            year=int(request.POST.get("year") or request.GET.get("year") or timezone.now().year),
            church=church,
            user=request.user,
            district=scope["district"],
            conference=scope["conference"],
        )
    except BudgetWorkflowError as exc:
        raise PermissionDenied(str(exc)) from exc

    if request.method == "POST":
        form = BudgetForm(
            request.POST,
            church=church,
            district=scope["district"],
            conference=scope["conference"],
            user=request.user,
            plan=draft_plan,
        )
        if form.is_valid():
            budget = form.save(commit=False)
            budget.plan = draft_plan
            apply_budget_scope(
                budget,
                church=church,
                district=scope["district"],
                conference=scope["conference"],
            )
            save_budget(budget, request.user, church, is_new=True)
            flash_success(request, "Budget line added.")
            return redirect(_list_redirect(budget.year, budget.level))
    else:
        form = BudgetForm(
            church=church,
            district=scope["district"],
            conference=scope["conference"],
            user=request.user,
            initial={"year": timezone.now().year, "level": level},
        )
    year = int(request.GET.get("year") or timezone.now().year)
    return render(request, "budgets/form.html", {
        "form": form,
        "title": "Add budget line",
        "scope_label": scope["scope_label"],
        "level": level,
        "cancel_url": _list_redirect(year, level),
    })


@budget_manage_required
def budget_edit(request, pk):
    try:
        budget, church = get_editable_budget(request, pk)
        scope = resolve_budget_scope(request, level=budget.level)
    except BudgetServiceError as exc:
        raise PermissionDenied(str(exc)) from exc

    old_amount = budget.amount
    if request.method == "POST":
        form = BudgetForm(
            request.POST,
            instance=budget,
            church=church,
            district=scope["district"],
            conference=scope["conference"],
            user=request.user,
            plan=budget.plan,
        )
        if form.is_valid():
            budget = form.save(commit=False)
            apply_budget_scope(
                budget,
                church=church,
                district=scope["district"],
                conference=scope["conference"],
            )
            save_budget(budget, request.user, church, is_new=False, old_amount=old_amount)
            flash_success(request, "Budget updated.")
            return redirect(_list_redirect(budget.year, budget.level))
    else:
        form = BudgetForm(
            instance=budget,
            church=church,
            district=scope["district"],
            conference=scope["conference"],
            user=request.user,
            plan=budget.plan,
        )
    return render(request, "budgets/form.html", {
        "form": form,
        "title": "Edit budget line",
        "budget": budget,
        "scope_label": scope["scope_label"],
        "cancel_url": _list_redirect(budget.year, budget.level),
    })


@budget_manage_required
@require_POST
def budget_delete(request, pk):
    budget, church = get_editable_budget(request, pk)
    year, level = budget.year, budget.level
    try:
        delete_budget(budget, request.user, church)
    except BudgetServiceError as exc:
        flash_exception(request, exc)
        return redirect(_list_redirect(year, level))
    flash_success(request, "Budget line removed.")
    return redirect(_list_redirect(year, level))


@budget_manage_required
@require_POST
def budget_clone(request):
    try:
        level = request.POST.get("level", "CHURCH").upper()
        scope = resolve_budget_scope(request, level=level)
    except BudgetServiceError as exc:
        raise PermissionDenied(str(exc)) from exc

    form = BudgetCloneForm(request.POST)
    if not form.is_valid():
        flash_exception(request, "Choose valid source and target years.")
        return redirect(_list_redirect(timezone.now().year, level))

    try:
        result = clone_budgets(
            source_year=form.cleaned_data["source_year"],
            target_year=form.cleaned_data["target_year"],
            level=level,
            church=scope["church"],
            district=scope["district"],
            conference=scope["conference"],
            user=request.user,
        )
    except BudgetServiceError as exc:
        flash_exception(request, exc)
        return redirect(_list_redirect(form.cleaned_data["source_year"], level))

    flash_success(
        request,
        f"Cloned {result['created']} line(s) to {form.cleaned_data['target_year']}"
        f" ({result['skipped']} skipped as duplicates).",
    )
    return redirect(_list_redirect(form.cleaned_data["target_year"], level))


def _redirect_plan_list(plan):
    level = plan.level
    year = plan.year
    return redirect(_list_redirect(year, level))


@budget_manage_required
@require_POST
def budget_plan_submit(request, pk):
    church = require_church(request)
    try:
        plan = get_plan_for_user(pk, request.user, church)
        submit_plan(plan, request.user)
    except (BudgetWorkflowError, BudgetServiceError) as exc:
        flash_exception(request, exc)
        return redirect(reverse("budgets:list"))
    flash_success(request, "Budget submitted for approval.")
    return _redirect_plan_list(plan)


@budget_view_required
@require_POST
def budget_plan_approve(request, pk):
    if not can_approve_budgets(request.user):
        raise PermissionDenied
    church = require_church(request)
    try:
        plan = get_plan_for_user(pk, request.user, church)
        approve_plan(plan, request.user)
    except (BudgetWorkflowError, BudgetServiceError) as exc:
        flash_exception(request, exc)
        return redirect(reverse("budgets:list"))
    flash_success(request, "Budget approved and is now in force.")
    return _redirect_plan_list(plan)


@budget_view_required
@require_POST
def budget_plan_reject(request, pk):
    if not can_approve_budgets(request.user):
        raise PermissionDenied
    church = require_church(request)
    reason = (request.POST.get("reason") or "").strip()
    try:
        plan = get_plan_for_user(pk, request.user, church)
        reject_plan(plan, request.user, reason)
    except (BudgetWorkflowError, BudgetServiceError) as exc:
        flash_exception(request, exc)
        return redirect(reverse("budgets:list"))
    flash_success(request, "Budget returned to draft.")
    return _redirect_plan_list(plan)


@budget_view_required
@require_POST
def budget_plan_lock(request, pk):
    if not can_lock_budgets(request.user):
        raise PermissionDenied
    church = require_church(request)
    try:
        plan = get_plan_for_user(pk, request.user, church)
        lock_plan(plan, request.user)
    except (BudgetWorkflowError, BudgetServiceError) as exc:
        flash_exception(request, exc)
        return redirect(reverse("budgets:list"))
    flash_success(request, "Budget year locked.")
    return _redirect_plan_list(plan)


@budget_view_required
@require_POST
def budget_plan_unlock(request, pk):
    if not can_lock_budgets(request.user):
        raise PermissionDenied
    church = require_church(request)
    reason = (request.POST.get("reason") or "").strip()
    try:
        plan = get_plan_for_user(pk, request.user, church)
        unlock_plan(plan, request.user, reason=reason)
    except (BudgetWorkflowError, BudgetServiceError) as exc:
        flash_exception(request, exc)
        return redirect(reverse("budgets:list"))
    flash_success(request, "Budget unlocked for changes via amendment.")
    return _redirect_plan_list(plan)


@budget_manage_required
@require_POST
def budget_plan_amend(request):
    level = request.POST.get("level", "CHURCH").upper()
    year = int(request.POST.get("year", timezone.now().year))
    try:
        scope = resolve_budget_scope(request, level=level)
    except BudgetServiceError as exc:
        raise PermissionDenied(str(exc)) from exc
    church = require_church(request)
    try:
        plan = open_amendment(
            level=level,
            year=year,
            church=church,
            user=request.user,
            district=scope["district"],
            conference=scope["conference"],
        )
    except (BudgetWorkflowError, BudgetServiceError) as exc:
        flash_exception(request, exc)
        return redirect(_list_redirect(year, level))
    flash_success(request, f"Amendment draft (revision {plan.revision}) opened.")
    return _redirect_plan_list(plan)
