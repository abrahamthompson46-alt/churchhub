"""Budget plan adoption workflow tests."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from permissions.roles import UserRole
from budgets.test_helpers import approved_plan_for_scope, create_budget_line
from budgets.workflow import (
    BudgetWorkflowError,
    approve_plan,
    control_plan_for_scope,
    ensure_draft_plan,
    reject_plan,
    submit_plan,
)
from organization.models import Church, Conference, District, Zone
from permissions.models import PermissionOverride
from permissions.services import ensure_permission_matrix
from sitecontrol.models import Denomination
from dashboard.models import Notification
from transactions.models import Account, BudgetPlan
from transactions.services import create_default_accounts

User = get_user_model()


class BudgetWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_permission_matrix()
        cls.denomination = Denomination.objects.create(code="bw1", name="BW Denom", is_active=True)
        cls.conference = Conference.objects.create(
            code="BW1", name="BW Conf", denomination=cls.denomination
        )
        cls.zone = Zone.objects.create(conference=cls.conference, code="BZ1", name="BW Zone")
        cls.district = District.objects.create(zone=cls.zone, code="BD1", name="BW District")
        cls.church = Church.objects.create(district=cls.district, code="BCH", name="BW Church")
        create_default_accounts(cls.church)
        cls.treasury = User.objects.create_user(
            username="bw_t",
            password="pass12345",
            role=UserRole.TREASURY,
            church=cls.church,
        )
        cls.pastor = User.objects.create_user(
            username="bw_p",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=cls.church,
        )
        from permissions.models import Permission, PermissionOverride

        ensure_permission_matrix()
        perm = Permission.objects.filter(codename="approve_budgets").first()
        if perm:
            PermissionOverride.objects.create(
                user=cls.pastor, permission=perm, granted=True, reason="test"
            )

    def test_draft_not_used_for_ledger_budget_lookup(self):
        from budgets.selectors import church_budget_line_for_account_year

        account = Account.objects.filter(church=self.church, account_type="EXPENSE").first()
        plan = ensure_draft_plan(
            level="CHURCH", year=2027, church=self.church, user=self.treasury
        )
        create_budget_line(
            plan=plan,
            church=self.church,
            year=2027,
            account=account,
            amount=Decimal("5000.00"),
            level="CHURCH",
        )
        approved_plan_for_scope(church=self.church, year=2026, level="CHURCH")
        create_budget_line(
            church=self.church,
            year=2026,
            account=account,
            amount=Decimal("1000.00"),
            level="CHURCH",
        )
        line = church_budget_line_for_account_year(self.church, account, 2027)
        self.assertIsNone(line)
        line_2026 = church_budget_line_for_account_year(self.church, account, 2026)
        self.assertIsNotNone(line_2026)

    def test_submit_approve_maker_checker(self):
        plan = ensure_draft_plan(
            level="CHURCH", year=2028, church=self.church, user=self.treasury
        )
        account = Account.objects.filter(church=self.church, account_type="EXPENSE").first()
        create_budget_line(
            plan=plan,
            church=self.church,
            year=2028,
            account=account,
            amount=Decimal("100.00"),
            level="CHURCH",
        )
        submit_plan(plan, self.treasury)
        plan.refresh_from_db()
        self.assertEqual(plan.status, BudgetPlan.STATUS_SUBMITTED)
        with self.assertRaises(BudgetWorkflowError):
            approve_plan(plan, self.treasury)
        approve_plan(plan, self.pastor)
        plan.refresh_from_db()
        self.assertEqual(plan.status, BudgetPlan.STATUS_APPROVED)
        adopted = control_plan_for_scope(
            level="CHURCH", year=2028, church=self.church
        )
        self.assertEqual(adopted.pk, plan.pk)

    def test_reject_returns_to_draft(self):
        plan = ensure_draft_plan(
            level="CHURCH", year=2029, church=self.church, user=self.treasury
        )
        account = Account.objects.filter(church=self.church, account_type="EXPENSE").first()
        create_budget_line(
            plan=plan,
            church=self.church,
            year=2029,
            account=account,
            amount=Decimal("50.00"),
            level="CHURCH",
        )
        submit_plan(plan, self.treasury)
        reject_plan(plan, self.pastor, "Numbers need board review")
        plan.refresh_from_db()
        self.assertEqual(plan.status, BudgetPlan.STATUS_DRAFT)

    def test_submit_notifies_approvers(self):
        plan = ensure_draft_plan(
            level="CHURCH", year=2030, church=self.church, user=self.treasury
        )
        account = Account.objects.filter(church=self.church, account_type="EXPENSE").first()
        create_budget_line(
            plan=plan,
            church=self.church,
            year=2030,
            account=account,
            amount=Decimal("75.00"),
            level="CHURCH",
        )
        submit_plan(plan, self.treasury)
        notes = Notification.objects.filter(
            user=self.pastor,
            event_key=f"budget.pending.{plan.pk}",
            read=False,
        )
        self.assertEqual(notes.count(), 1)
        self.assertIn("awaiting approval", notes.first().title.lower())

    def test_approve_clears_pending_and_notifies_submitter(self):
        plan = ensure_draft_plan(
            level="CHURCH", year=2031, church=self.church, user=self.treasury
        )
        account = Account.objects.filter(church=self.church, account_type="EXPENSE").first()
        create_budget_line(
            plan=plan,
            church=self.church,
            year=2031,
            account=account,
            amount=Decimal("90.00"),
            level="CHURCH",
        )
        submit_plan(plan, self.treasury)
        approve_plan(plan, self.pastor)
        self.assertFalse(
            Notification.objects.filter(
                event_key=f"budget.pending.{plan.pk}", read=False
            ).exists()
        )
        outcome = Notification.objects.filter(
            user=self.treasury, event_key=f"budget.approved.{plan.pk}"
        )
        self.assertEqual(outcome.count(), 1)