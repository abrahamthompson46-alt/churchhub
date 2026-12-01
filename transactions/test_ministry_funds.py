"""Tests for designated ministry fund balance helpers."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import UserRole
from ledger.models import LedgerCategory
from ledger.services import build_entry_draft, post_ledger_entry, seed_ledger
from organization.models import Church, Conference, District, Zone
from remittance.services import ensure_default_policies_for_church
from transactions.ministry_funds import (
    account_net_activity,
    ministry_fund_balances,
)
from transactions.models import Account
from django.utils import timezone

from transactions.services import approve_transaction, open_working_day

User = get_user_model()


class MinistryFundsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        conference = Conference.objects.create(code="MF", name="MF Conference")
        zone = Zone.objects.create(conference=conference, code="MZ", name="MF Zone")
        district = District.objects.create(zone=zone, code="MD", name="MF District")
        cls.church = Church.objects.create(district=district, code="MFCH", name="MF Church")
        seed_ledger(cls.church)
        ensure_default_policies_for_church(cls.church)
        cls.treasury = User.objects.create_user(
            username="mf_t",
            password="pass12345",
            role=UserRole.TREASURY,
            church=cls.church,
        )
        cls.pastor = User.objects.create_user(
            username="mf_p",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=cls.church,
        )

    def setUp(self):
        open_working_day(self.church, timezone.localdate(), self.treasury)

    def _approve_if_needed(self, txn):
        if txn.approval_status == "PENDING":
            approve_transaction(txn, self.pastor)

    def test_account_net_activity_credit_normal_after_receipt_and_expense(self):
        rec = LedgerCategory.objects.get(church=self.church, code="REC_SS_CASH")
        exp = LedgerCategory.objects.get(church=self.church, code="EXP_SS_CASH")
        ss = Account.objects.get(church=self.church, name="Sabbath School Offering")
        txn = post_ledger_entry(
            self.church,
            self.treasury,
            build_entry_draft(rec, Decimal("200.00"), "SS collection", None),
        )
        self._approve_if_needed(txn)
        exp_txn = post_ledger_entry(
            self.church,
            self.treasury,
            build_entry_draft(exp, Decimal("150.00"), "SS supplies", None),
        )
        self._approve_if_needed(exp_txn)
        balance = account_net_activity(self.church, ss)
        self.assertEqual(balance, Decimal("50.00"))

    def test_ministry_fund_balances_lists_active_pots(self):
        rec = LedgerCategory.objects.get(church=self.church, code="REC_WM_CASH")
        txn = post_ledger_entry(
            self.church,
            self.treasury,
            build_entry_draft(rec, Decimal("40.00"), "WM offering", None),
        )
        self._approve_if_needed(txn)
        rows = ministry_fund_balances(self.church)
        names = {r["name"] for r in rows}
        self.assertIn("Women's Ministries Offering", names)
        wm = next(r for r in rows if r["name"] == "Women's Ministries Offering")
        self.assertEqual(wm["balance"], Decimal("40.00"))