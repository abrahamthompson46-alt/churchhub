"""Cross-path guards and smart settlement period defaults."""

from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from organization.models import Church, Conference, District, Zone
from permissions.roles import UserRole
from permissions.services import ensure_permission_matrix
from remittance.cross_path import (
    bank_remit_blocked_months,
    default_church_settlement_period,
)
from remittance.forms import SettlementDraftForm
from sitecontrol.models import Denomination
from transactions.models import MonthlyCutoff
from transactions.services import (
    approve_transaction,
    open_working_day,
    record_district_remittance,
    record_receipt,
)
from django.contrib.auth import get_user_model

User = get_user_model()


class SettlementPeriodSmartTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_permission_matrix()
        cls.denom = Denomination.objects.create(code="xpd", name="XPD", is_active=True)
        conf = Conference.objects.create(code="XPC", name="X Conf", denomination=cls.denom)
        zone = Zone.objects.create(conference=conf, code="XPZ", name="X Zone")
        dist = District.objects.create(zone=zone, code="XPD", name="X Dist")
        cls.church = Church.objects.create(district=dist, code="XPCH", name="X Church")
        cls.treasurer = User.objects.create_user(
            username="xpd_treas",
            password="pass12345",
            role=UserRole.TREASURY,
            church=cls.church,
        )
        cls.pastor = User.objects.create_user(
            username="xpd_pastor",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=cls.church,
        )

    def test_default_period_shifts_when_current_month_bank_remitted(self):
        today = timezone.localdate()
        open_working_day(self.church, today, self.treasurer)
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("50.00"),
        )
        approve_transaction(txn, self.pastor)
        remit = record_district_remittance(
            church=self.church,
            created_by=self.treasurer,
            amount=Decimal("0.00"),
            month_date=today,
        )
        approve_transaction(remit, self.pastor)

        start, end = default_church_settlement_period(self.church, today)
        self.assertLess(end, today.replace(day=1))
        self.assertNotIn(
            today.replace(day=1),
            bank_remit_blocked_months(self.church, start, end),
        )

    def test_draft_form_rejects_overlapping_bank_remit_month(self):
        today = timezone.localdate()
        month = today.replace(day=1)
        MonthlyCutoff.objects.update_or_create(
            church=self.church,
            month=month,
            defaults={"total_tithe": Decimal("0"), "total_combined": Decimal("0"), "transferred": True},
        )
        form = SettlementDraftForm(
            data={
                "offering_type": "TITHE",
                "period_start": date(today.year, today.month, 1),
                "period_end": today,
            },
            church=self.church,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("bank remittance", str(form.errors).lower())