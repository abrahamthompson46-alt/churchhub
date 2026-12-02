"""Remittance policy and welfare forms."""

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from church_system.widgets import input_attrs, select_attrs, textarea_attrs
from remittance.cross_path import parse_settlement_month, settlement_month_bounds
from remittance.models import RemittancePolicy, WelfareAssistanceCase
from remittance.services import get_unit_choices


class RemittancePolicyForm(forms.ModelForm):
    class Meta:
        model = RemittancePolicy
        fields = (
            "offering_type",
            "application_scope",
            "unit_type",
            "unit_id",
            "retain_percent",
            "remit_percent",
            "effective_from",
            "effective_to",
            "is_active",
            "notes",
        )
        widgets = {
            "offering_type": forms.Select(attrs=select_attrs()),
            "application_scope": forms.Select(attrs=select_attrs()),
            "unit_type": forms.Select(attrs=select_attrs()),
            "retain_percent": forms.NumberInput(attrs=input_attrs(step="0.01", min="0", max="100")),
            "remit_percent": forms.NumberInput(attrs=input_attrs(step="0.01", min="0", max="100")),
            "effective_from": forms.DateInput(attrs=input_attrs(type="date")),
            "effective_to": forms.DateInput(attrs=input_attrs(type="date")),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "notes": forms.Textarea(attrs=textarea_attrs(rows=3)),
        }

    def __init__(self, *args, church=None, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.church = church
        self.user = user
        unit_type = (
            self.data.get("unit_type")
            or (self.instance.unit_type if self.instance.pk else None)
            or self.initial.get("unit_type", "CHURCH")
        )
        choices = get_unit_choices(unit_type, church=church, user=user)
        initial_unit = (
            self.data.get("unit_id")
            or (str(self.instance.unit_id) if self.instance.pk else None)
            or self.initial.get("unit_id", "")
        )
        self.fields["unit_id"] = forms.ChoiceField(
            choices=choices or [("", "Select unit")],
            widget=forms.Select(attrs=select_attrs()),
            initial=initial_unit,
        )

    def clean(self):
        cleaned = super().clean()
        retain = cleaned.get("retain_percent")
        remit = cleaned.get("remit_percent")
        if retain is not None and remit is not None:
            if Decimal(str(retain)) + Decimal(str(remit)) != Decimal("100"):
                raise ValidationError("Retain and remit percentages must sum to 100.")

        raw_unit = self.data.get("unit_id") if self.data else None
        unit_type = cleaned.get("unit_type")
        if not unit_type and self.data:
            unit_type = self.data.get("unit_type")
        if raw_unit and self.user and unit_type:
            allowed = {
                choice_id
                for choice_id, _label in self.fields["unit_id"].choices
                if choice_id
            }
            if str(raw_unit) not in allowed:
                from remittance.services import log_remittance_scope_violation

                log_remittance_scope_violation(
                    self.user,
                    unit_type,
                    raw_unit,
                    reason="RemittancePolicyForm rejected out-of-scope unit_id",
                    church=self.church,
                )
        return cleaned


class SettlementDraftForm(forms.Form):
    offering_type = forms.ChoiceField(
        choices=RemittancePolicy.OFFERING_TYPES,
        widget=forms.Select(attrs=select_attrs(style="max-width:9.5rem;")),
    )
    settlement_month = forms.CharField(
        label="Month",
        widget=forms.DateInput(
            attrs=input_attrs(type="month", style="max-width:10rem;"),
        ),
        help_text="Full calendar month — matches business-month remittance.",
    )

    def __init__(self, *args, church=None, **kwargs):
        self.church = church
        super().__init__(*args, **kwargs)
        if not self.data and self.initial.get("settlement_month") is None:
            for key in ("settlement_month", "period_start"):
                if key in self.initial:
                    raw = self.initial[key]
                    try:
                        anchor = parse_settlement_month(raw)
                        self.initial["settlement_month"] = anchor.strftime("%Y-%m")
                    except ValueError:
                        pass
                    break

    def clean_settlement_month(self):
        raw = self.cleaned_data.get("settlement_month")
        try:
            return parse_settlement_month(raw)
        except ValueError as exc:
            raise ValidationError("Select a valid month.") from exc

    def _validate_bank_remit_window(self, church, start, end, offering_type=None):
        if not church or not start or not end:
            return
        from remittance.cross_path import bank_remit_blocked_months

        if offering_type and offering_type not in _PAYABLE_OFFERING_TYPES:
            return
        blocked = bank_remit_blocked_months(church, start, end)
        if not blocked:
            return
        labels = ", ".join(m.strftime("%B %Y") for m in blocked)
        raise ValidationError(
            f"District bank remittance is already recorded for {labels}. "
            "Shorten the period so it does not include those months "
            "(settlement is ledger-only; cash was already posted on the Remittance desk)."
        )

    def clean(self):
        cleaned = super().clean()
        month_anchor = cleaned.get("settlement_month")
        if not month_anchor:
            return cleaned
        start, end = settlement_month_bounds(month_anchor)
        cleaned["period_start"] = start
        cleaned["period_end"] = end
        if self.church:
            self._validate_bank_remit_window(
                self.church,
                start,
                end,
                offering_type=cleaned.get("offering_type"),
            )
        return cleaned


_PAYABLE_OFFERING_TYPES = ("TITHE", "COMBINED")


class HierarchySettlementDraftForm(SettlementDraftForm):
    """Draft from a hierarchy unit (district, conference, union, GC)."""

    from_unit = forms.ChoiceField(
        widget=forms.Select(attrs=select_attrs(style="max-width:14rem;")),
        label="From unit",
    )

    def __init__(self, *args, user=None, church=None, desk_choices=None, **kwargs):
        super().__init__(*args, church=church, **kwargs)
        choices = desk_choices or []
        self.fields["from_unit"].choices = [("", "Select unit")] + [
            (f"{unit_type}:{unit_id}", label)
            for unit_type, unit_id, label in choices
        ]
        self.fields["from_unit"].widget.attrs.setdefault("style", "max-width:14rem;")

    def clean_from_unit(self):
        raw = self.cleaned_data.get("from_unit") or ""
        if not raw or ":" not in raw:
            raise ValidationError("Select the unit sending this settlement.")
        unit_type, unit_id = raw.split(":", 1)
        return unit_type.upper(), unit_id

    def clean(self):
        cleaned = super().clean()
        from_unit = cleaned.get("from_unit")
        if from_unit and from_unit[0] == "CHURCH":
            from remittance import selectors

            church = selectors.church_by_pk(from_unit[1])
            self._validate_bank_remit_window(
                church,
                cleaned.get("period_start"),
                cleaned.get("period_end"),
                offering_type=cleaned.get("offering_type"),
            )
        return cleaned


class WelfareCaseForm(forms.Form):
    member = forms.CharField(widget=forms.HiddenInput())
    assistance_type = forms.ChoiceField(
        choices=WelfareAssistanceCase.ASSISTANCE_TYPES,
        widget=forms.Select(attrs=select_attrs()),
        initial="OTHER",
    )
    priority = forms.ChoiceField(
        choices=WelfareAssistanceCase.PRIORITY_CHOICES,
        widget=forms.Select(attrs=select_attrs()),
        initial="NORMAL",
    )
    amount_requested = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(attrs=input_attrs(step="0.01", min="0.01")),
    )
    reason = forms.CharField(
        widget=forms.Textarea(attrs=textarea_attrs(rows=2)),
    )

    def __init__(self, *args, church=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.church = church

    def clean(self):
        cleaned = super().clean()
        member_id = cleaned.get("member")
        if not member_id:
            raise ValidationError({"member": "Select a member."})
        from members.models import Member

        if not self.church:
            raise ValidationError({"member": "Church context is required."})
        try:
            cleaned["member_obj"] = Member.objects.get(
                pk=member_id,
                church=self.church,
                is_active=True,
            )
        except (Member.DoesNotExist, ValueError):
            raise ValidationError({"member": "Select a valid active member."})
        return cleaned


class WelfareApproveForm(forms.Form):
    amount_approved = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        required=False,
        widget=forms.NumberInput(attrs=input_attrs(step="0.01", min="0.01")),
        help_text="Leave blank to approve the full requested amount.",
    )


class WelfareRejectForm(forms.Form):
    rejection_reason = forms.CharField(
        widget=forms.Textarea(attrs=textarea_attrs(rows=2)),
        required=False,
    )


class WelfareReviewForm(forms.Form):
    review_notes = forms.CharField(
        widget=forms.Textarea(attrs=textarea_attrs(rows=2)),
        required=False,
    )


class WelfareDisburseForm(forms.Form):
    payment_account_type = forms.ChoiceField(
        choices=(("CASH", "Cash"), ("BANK", "Bank")),
        widget=forms.Select(attrs=select_attrs()),
        initial="CASH",
    )


class WelfareContributionForm(forms.Form):
    member = forms.CharField(widget=forms.HiddenInput())
    amount = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(attrs=input_attrs(step="0.01", min="0.01")),
    )
    contribution_date = forms.DateField(
        widget=forms.DateInput(attrs=input_attrs(type="date")),
    )
    payment_account_type = forms.ChoiceField(
        choices=(("CASH", "Cash"), ("BANK", "Bank")),
        widget=forms.Select(attrs=select_attrs()),
        initial="CASH",
    )
    notes = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs=input_attrs()),
    )

    def __init__(self, *args, church=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.church = church
        if church and not self.data:
            from transactions.services import resolve_transaction_date

            self.fields["contribution_date"].initial = resolve_transaction_date(church)

    def clean(self):
        cleaned = super().clean()
        member_id = cleaned.get("member")
        if not member_id:
            raise ValidationError({"member": "Select a member."})
        from members.models import Member

        if not self.church:
            raise ValidationError({"member": "Church context is required."})
        try:
            cleaned["member_obj"] = Member.objects.get(
                pk=member_id,
                church=self.church,
                is_active=True,
            )
        except (Member.DoesNotExist, ValueError):
            raise ValidationError({"member": "Select a valid active member."})
        return cleaned


class WelfareCaseAttachmentForm(forms.Form):
    label = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs=input_attrs()),
    )
    file = forms.FileField()

    def clean_file(self):
        from church_system.uploads import validate_upload

        uploaded = self.cleaned_data.get("file")
        validate_upload(uploaded, kind="document")
        return uploaded
