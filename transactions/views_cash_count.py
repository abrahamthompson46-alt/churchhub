"""Physical cash count versus book balances."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import redirect, render

from church_system.church_scope import require_church
from church_system.flash import flash_exception, flash_success
from permissions.checks import can_record_cash_counts, can_view_cash_counts
from transactions import selectors
from transactions.forms import CashCountForm
from transactions.services import record_cash_count, resolve_transaction_date
from transactions.treasury import get_cash_position


def _cash_count_view_required(view_func):
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not can_view_cash_counts(request.user):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return _wrapped


def _cash_count_record_required(view_func):
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not can_record_cash_counts(request.user):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return _wrapped


@_cash_count_view_required
def cash_count_list(request):
    counts = Paginator(selectors.cash_counts_qs(request), 25).get_page(request.GET.get("page"))
    return render(
        request,
        "transactions/cash_count_list.html",
        {
            "counts": counts,
            "page_obj": counts,
            "can_record": can_record_cash_counts(request.user),
        },
    )


@_cash_count_record_required
def cash_count_create(request):
    church = require_church(request)
    count_date = resolve_transaction_date(church)
    books = get_cash_position(church, as_of=count_date)
    form = CashCountForm(
        request.POST or None,
        initial={"count_date": count_date, "counted_petty_cash": 0},
    )
    if request.method == "POST" and form.is_valid():
        try:
            record = record_cash_count(
                church,
                request.user,
                count_date=form.cleaned_data["count_date"],
                counted_cash=form.cleaned_data["counted_cash"],
                counted_petty_cash=form.cleaned_data["counted_petty_cash"],
                notes=form.cleaned_data.get("notes", ""),
                witness_name=form.cleaned_data.get("witness_name", ""),
            )
            if record.is_balanced:
                flash_success(request, "Cash count recorded. Till matches the books.")
            else:
                flash_success(
                    request,
                    "Cash count recorded. Variance saved — investigate before locking the period.",
                )
            return redirect("transactions:cash_count_detail", pk=record.pk)
        except ValueError as exc:
            flash_exception(request, str(exc))
    return render(
        request,
        "transactions/cash_count_form.html",
        {
            "form": form,
            "books": books,
            "count_date": count_date,
        },
    )


@_cash_count_view_required
def cash_count_detail(request, pk):
    record = selectors.cash_count_for_request(request, pk)
    return render(request, "transactions/cash_count_detail.html", {"record": record})
