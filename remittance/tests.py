"""Tests for remittance policy splits, settlements, and welfare."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserRole
from members.models import Gender, Member
from organization.models import Church, Conference, District, Zone
from remittance.models import RemittancePolicy
from remittance.services import (
    RemittancePolicyError,
    approve_welfare_case,
    calculate_split,
    create_settlement_draft,
    create_welfare_case,
    disburse_welfare_case,
    ensure_hierarchy_settlement_policies,
    get_church_collection_policy,
    outstanding_district_remittance_parts,
    post_offering_credit_lines,
    post_settlement_batch,
)
from transactions.treasury import get_cash_position
from transactions.models import Account, Transaction, TransactionLine
from transactions.services import (
    approve_transaction,
    open_working_day,
    record_district_remittance,
    record_receipt,
    validate_transaction_balance,
)

User = get_user_model()


class RemittancePolicyTests(TestCase):
    def setUp(self):
        conf = Conference.objects.create(name="Test Conf", code="TC")
        zone = Zone.objects.create(name="Zone 1", code="Z1", conference=conf)
        district = District.objects.create(name="District 1", code="D1", zone=zone)
        self.church = Church.objects.create(name="Church 1", code="C1", district=district)
        self.treasurer = User.objects.create_user(
            username="treasury",
            password="pass12345",
            role="TREASURY",
            church=self.church,
        )
        self.pastor = User.objects.create_user(
            username="pastor",
            password="pass12345",
            role="LOCAL_PASTOR",
            church=self.church,
        )
        self.gl_checker = User.objects.create_user(
            username="pastor_gl_checker",
            password="pass12345",
            role="LOCAL_PASTOR",
            church=self.church,
        )
        self.member = Member.objects.create(
            church=self.church,
            first_name="Jane",
            last_name="Doe",
            gender=Gender.FEMALE,
        )
        open_working_day(self.church, timezone.localdate(), self.pastor)

    def test_default_church_combined_policy_is_fifty_fifty(self):
        policy = get_church_collection_policy(self.church, "COMBINED")
        self.assertIsNotNone(policy)
        self.assertEqual(policy.retain_percent, Decimal("50.00"))
        self.assertEqual(policy.remit_percent, Decimal("50.00"))

    def test_calculate_split(self):
        retain, remit = calculate_split(Decimal("100.00"), Decimal("50.00"), Decimal("50.00"))
        self.assertEqual(retain, Decimal("50.00"))
        self.assertEqual(remit, Decimal("50.00"))

    def test_combined_receipt_splits_on_gross_collection(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            combined_amount=Decimal("100.00"),
        )
        validate_transaction_balance(txn)
        lines = {
            line.account.account_type: line.amount
            for line in txn.lines.select_related("account")
        }
        self.assertEqual(lines["COMBINED_RETENTION"], Decimal("-50.00"))
        self.assertEqual(lines["COMBINED_REMIT_PAYABLE"], Decimal("-50.00"))

        retention = txn.lines.get(account__account_type="COMBINED_RETENTION")
        remit = txn.lines.get(account__account_type="COMBINED_REMIT_PAYABLE")
        self.assertEqual(retention.fund, "COMBINED_RETENTION")
        self.assertEqual(remit.fund, "COMBINED_TRUST")

    def test_tithe_receipt_posts_to_remit_payable(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("200.00"),
        )
        line = txn.lines.get(account__account_type="TITHE_REMIT_PAYABLE")
        self.assertEqual(line.amount, Decimal("-200.00"))
        self.assertEqual(line.fund, "TITHE_TRUST")

    def test_welfare_receipt_posts_to_welfare_fund(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            special_offerings={"WELFARE": Decimal("80.00")},
            member=self.member,
        )
        line = txn.lines.get(account__account_type="WELFARE_FUND")
        self.assertEqual(line.amount, Decimal("-80.00"))
        self.assertEqual(line.fund, "WELFARE")

    def test_policy_is_configurable_not_hardcoded(self):
        policy = get_church_collection_policy(self.church, "COMBINED")
        policy.retain_percent = Decimal("40.00")
        policy.remit_percent = Decimal("60.00")
        policy.save()

        trx = Transaction.objects.create(
            transaction_type="RECEIPT",
            church=self.church,
            created_by=self.treasurer,
            date=timezone.now().date(),
        )
        TransactionLine.objects.create(
            transaction=trx,
            account=Account.objects.get(church=self.church, name="Cash"),
            amount=Decimal("100.00"),
        )
        retain, remit = post_offering_credit_lines(trx, self.church, "COMBINED", Decimal("100.00"))
        self.assertEqual(retain, Decimal("40.00"))
        self.assertEqual(remit, Decimal("60.00"))

    def test_settlement_draft_from_church_remit_payable(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            combined_amount=Decimal("100.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="COMBINED",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        self.assertEqual(batch.status, "DRAFT")
        self.assertEqual(batch.gross_received, Decimal("50.00"))
        self.assertEqual(batch.remit_amount, Decimal("50.00"))
        self.assertEqual(batch.retain_amount, Decimal("0.00"))

        post_settlement_batch(batch, self.pastor)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "POSTED")

    def test_church_settlement_requires_distinct_authorized_checker(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("40.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        with self.assertRaises(RemittancePolicyError) as exc:
            post_settlement_batch(batch, self.treasurer)
        self.assertIn("authorized checker", str(exc.exception).lower())
        batch.refresh_from_db()
        self.assertEqual(batch.status, "DRAFT")

    def test_church_settlement_requires_open_working_day(self):
        from transactions.services import WorkingDayClosedError, close_working_day

        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("50.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        close_working_day(self.church, self.pastor)
        with self.assertRaises(WorkingDayClosedError):
            post_settlement_batch(batch, self.pastor)

    def test_district_settlement_requires_open_working_day_on_child_church(self):
        from transactions.services import WorkingDayClosedError, close_working_day

        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("100.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        church_batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        post_settlement_batch(church_batch, self.pastor)
        ensure_hierarchy_settlement_policies(self.church)
        district_batch = create_settlement_draft(
            from_unit_type="DISTRICT",
            from_unit_id=self.church.district.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
        )
        close_working_day(self.church, self.pastor)
        with self.assertRaises(WorkingDayClosedError):
            post_settlement_batch(district_batch, self.pastor)

    def test_district_settlement_posts_on_child_church_coa(self):
        """District→conference posting writes church-scoped clearing journals."""
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("100.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        church_batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        post_settlement_batch(church_batch, self.pastor)

        ensure_hierarchy_settlement_policies(self.church)
        district_batch = create_settlement_draft(
            from_unit_type="DISTRICT",
            from_unit_id=self.church.district.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
        )
        self.assertEqual(district_batch.status, "DRAFT")
        self.assertGreater(district_batch.gross_received, Decimal("0.00"))

        posted = post_settlement_batch(district_batch, self.pastor)
        self.assertEqual(posted.status, "POSTED")
        self.assertTrue(posted.lines.exists())
        line = posted.lines.select_related("source_transaction").first()
        trx = line.source_transaction
        self.assertEqual(trx.church_id, self.church.pk)
        self.assertEqual(trx.approval_status, "APPROVED")
        validate_transaction_balance(trx)
        debit = trx.lines.get(amount__gt=0)
        credit = trx.lines.get(amount__lt=0)
        self.assertEqual(debit.account.code, "DISTRICT_TITHE_REMIT")
        self.assertEqual(credit.account.code, "CONF_TITHE_REMIT")

    def test_district_settlement_post_view_allowed(self):
        from remittance.views import _batch_can_post

        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("100.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        church_batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        post_settlement_batch(church_batch, self.pastor)
        ensure_hierarchy_settlement_policies(self.church)
        district_batch = create_settlement_draft(
            from_unit_type="DISTRICT",
            from_unit_id=self.church.district.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
        )
        self.assertTrue(_batch_can_post(self.pastor, district_batch, self.church))
        self.client.login(username="pastor", password="pass12345")
        session = self.client.session
        session["current_church_id"] = str(self.church.pk)
        session.save()
        response = self.client.post(
            reverse("remittance:settlement_post", args=[district_batch.pk])
        )
        self.assertEqual(response.status_code, 302)
        district_batch.refresh_from_db()
        self.assertEqual(district_batch.status, "POSTED")

    def test_union_settlement_post_still_refused(self):
        """Union/GC batches stay DRAFT until those clearing postings exist."""
        from organization.models import GeneralConference, Union
        from remittance.models import SettlementBatch

        gc = GeneralConference.objects.create(name="Test GC", code="TGC")
        union = Union.objects.create(name="Test Union", code="TU", general_conference=gc)
        batch = SettlementBatch.objects.create(
            offering_type="TITHE",
            from_unit_type="UNION",
            from_unit_id=union.pk,
            to_unit_type="GENERAL_CONFERENCE",
            to_unit_id=gc.pk,
            period_start=timezone.now().date().replace(day=1),
            period_end=timezone.now().date(),
            gross_received=Decimal("10.00"),
            retain_amount=Decimal("0.00"),
            remit_amount=Decimal("10.00"),
            status="DRAFT",
            created_by=self.treasurer,
        )
        with self.assertRaises(RemittancePolicyError) as ctx:
            post_settlement_batch(batch, self.pastor)
        self.assertIn("not yet implemented", str(ctx.exception).lower())
        batch.refresh_from_db()
        self.assertEqual(batch.status, "DRAFT")

    def test_hierarchy_settlement_policies_seeded(self):
        created = ensure_hierarchy_settlement_policies(self.church)
        self.assertTrue(created or RemittancePolicy.objects.filter(
            unit_type="DISTRICT",
            unit_id=self.church.district.pk,
            application_scope="SETTLEMENT_FROM_BELOW",
        ).exists())

    def test_welfare_case_workflow(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            special_offerings={"WELFARE": Decimal("500.00")},
        )
        approve_transaction(txn, self.pastor)
        case = create_welfare_case(
            church=self.church,
            member=self.member,
            amount_requested=Decimal("100.00"),
            reason="Medical support",
            user=self.treasurer,
        )
        self.assertEqual(case.status, "PENDING")

        approve_welfare_case(case, self.pastor, amount_approved=Decimal("75.00"))
        case.refresh_from_db()
        self.assertEqual(case.status, "APPROVED")
        self.assertEqual(case.amount_approved, Decimal("75.00"))

        case, trx = disburse_welfare_case(case, self.gl_checker)
        self.assertEqual(case.status, "DISBURSED")
        validate_transaction_balance(trx)
        self.assertEqual(trx.lines.count(), 2)
        welfare_line = trx.lines.get(account__account_type="WELFARE_FUND")
        cash_line = trx.lines.get(account__account_type="CASH")
        self.assertEqual(welfare_line.amount, Decimal("75.00"))
        self.assertEqual(cash_line.amount, Decimal("-75.00"))

    def test_missing_policy_raises(self):
        RemittancePolicy.objects.filter(
            unit_type="CHURCH",
            unit_id=self.church.pk,
            offering_type="COMBINED",
        ).delete()
        with self.assertRaises(RemittancePolicyError):
            record_receipt(
                church=self.church,
                created_by=self.treasurer,
                combined_amount=Decimal("10.00"),
            )

    def test_duplicate_settlement_blocked(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("50.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        kwargs = dict(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        create_settlement_draft(**kwargs)
        with self.assertRaises(RemittancePolicyError):
            create_settlement_draft(**kwargs)

    def test_settlement_blocked_after_bank_remittance(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("100.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        remit = record_district_remittance(
            church=self.church,
            created_by=self.treasurer,
            amount=Decimal("0.00"),
            month_date=today,
        )
        approve_transaction(remit, self.pastor)
        with self.assertRaises(RemittancePolicyError) as ctx:
            create_settlement_draft(
                from_unit_type="CHURCH",
                from_unit_id=self.church.pk,
                offering_type="TITHE",
                period_start=today.replace(day=1),
                period_end=today,
                user=self.treasurer,
                church=self.church,
            )
        self.assertIn("monthly cut-off", str(ctx.exception).lower())

    def test_bank_remittance_after_posted_settlement_moves_bank(self):
        """Settlement reclasses payable; bank remittance clears clearing and cash."""
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("80.00"),
            payment_account_type="BANK",
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        post_settlement_batch(batch, self.pastor)
        self.assertEqual(outstanding_district_remittance_parts(self.church)["tithe"], Decimal("80.00"))
        bank_before = get_cash_position(self.church)["bank"]
        remit = record_district_remittance(
            church=self.church,
            created_by=self.treasurer,
            amount=Decimal("0.00"),
            payment_account_type="BANK",
            month_date=today,
        )
        approve_transaction(remit, self.pastor)
        bank_after = get_cash_position(self.church)["bank"]
        self.assertEqual(bank_before - bank_after, Decimal("80.00"))
        clearing = Account.objects.get(church=self.church, code="DISTRICT_TITHE_REMIT")
        self.assertEqual(
            remit.lines.filter(account=clearing).aggregate(t=Sum("amount"))["t"],
            Decimal("80.00"),
        )
        self.assertFalse(remit.lines.filter(account__account_type="TITHE_REMIT_PAYABLE").exists())
        self.assertEqual(outstanding_district_remittance_parts(self.church)["total"], Decimal("0.00"))

    def test_remittance_payment_notifies_district_recipients(self):
        from dashboard.models import Notification

        from permissions.org_scope import OrgScopeLevel, apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        district_officer = User.objects.create_user(
            username="district_t",
            password="pass12345",
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
        )
        apply_org_scope(
            district_officer,
            role=UserRole.DISTRICT_PASTOR,
            scope_level=OrgScopeLevel.DISTRICT,
            church=self.church,
            district=self.church.district,
        )
        district_officer.save()
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("50.00"),
            payment_account_type="BANK",
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        remit = record_district_remittance(
            church=self.church,
            created_by=self.treasurer,
            amount=Decimal("0.00"),
            payment_account_type="BANK",
            month_date=today,
        )
        with self.captureOnCommitCallbacks(execute=True):
            approve_transaction(remit, self.pastor)
        self.assertTrue(
            Notification.objects.filter(
                user=district_officer,
                title__icontains="Remittance received",
            ).exists()
        )

    def test_inbound_receipt_created_and_district_confirms(self):
        from accounts.mfa import SESSION_MFA_VERIFIED
        from django.test import Client
        from permissions.checks import can_post_settlements
        from permissions.org_scope import OrgScopeLevel, apply_org_scope
        from permissions.services import ensure_permission_matrix
        from remittance.inbound_receipt import can_confirm_inbound_receipt, confirm_inbound_receipt
        from remittance.models import RemittanceInboundReceipt

        ensure_permission_matrix()
        district_checker = User.objects.create_user(
            username="district_checker",
            password="pass12345",
            role=UserRole.DISTRICT_TREASURY,
            church=self.church,
        )
        apply_org_scope(
            district_checker,
            role=UserRole.DISTRICT_TREASURY,
            scope_level=OrgScopeLevel.DISTRICT,
            church=self.church,
            district=self.church.district,
        )
        district_checker.save()
        self.assertTrue(can_post_settlements(district_checker))

        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("40.00"),
            payment_account_type="BANK",
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        remit = record_district_remittance(
            church=self.church,
            created_by=self.treasurer,
            amount=Decimal("0.00"),
            payment_account_type="BANK",
            month_date=today,
        )
        with self.captureOnCommitCallbacks(execute=True):
            approve_transaction(remit, self.pastor)
        receipt = RemittanceInboundReceipt.objects.get(transaction=remit)
        self.assertEqual(receipt.status, RemittanceInboundReceipt.STATUS_PENDING)
        self.assertFalse(can_confirm_inbound_receipt(self.treasurer, receipt))

        from remittance.inbound_receipt import inbound_confirm_settlements_url

        client = Client()
        self.assertTrue(client.login(username="district_checker", password="pass12345"))
        session = client.session
        session["current_church_id"] = str(self.church.id)
        session[SESSION_MFA_VERIFIED] = True
        session.save()
        deep_link = inbound_confirm_settlements_url(receipt=receipt)
        response = client.get(deep_link)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Confirm received")
        self.assertContains(response, "Reject")
        self.assertContains(response, f'id="inbound-receipt-{receipt.pk}"')

        with self.captureOnCommitCallbacks(execute=True):
            confirm_inbound_receipt(receipt, district_checker, notes="Bank ref 123")
        receipt.refresh_from_db()
        self.assertEqual(receipt.status, RemittanceInboundReceipt.STATUS_CONFIRMED)
        self.assertEqual(receipt.confirmed_by_id, district_checker.pk)

        response = client.get(deep_link)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Confirm received")

    def test_upward_post_override_when_gate_off(self):
        from types import SimpleNamespace

        from remittance.hierarchy_posting import upward_confirm_gate_enabled
        from remittance.inbound_receipt import (
            log_upward_post_inbound_override,
            pending_inbound_for_upward_post,
        )
        from sitecontrol.models import Denomination

        today = timezone.now().date()
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("30.00"),
            payment_account_type="BANK",
        )
        approve_transaction(txn, self.pastor)
        remit = record_district_remittance(
            church=self.church,
            created_by=self.treasurer,
            amount=Decimal("0.00"),
            payment_account_type="BANK",
            month_date=today,
        )
        with self.captureOnCommitCallbacks(execute=True):
            approve_transaction(remit, self.pastor)
        batch = SimpleNamespace(
            pk="00000000-0000-0000-0000-000000000099",
            from_unit_type="DISTRICT",
            to_unit_type="CONFERENCE",
            from_unit_id=self.church.district_id,
            period_start=today.replace(day=1),
            period_end=today,
        )
        self.assertIsNotNone(pending_inbound_for_upward_post(batch))
        from church_system.denomination_scope import get_church_denomination

        denom = get_church_denomination(self.church)
        if isinstance(denom, Denomination):
            pass
        elif denom is not None:
            denom = Denomination.objects.filter(pk=getattr(denom, "pk", denom)).first()
        if denom:
            denom.remittance_block_upward_without_confirm = False
            denom.save(update_fields=["remittance_block_upward_without_confirm"])
            self.assertFalse(upward_confirm_gate_enabled(denom))
        log_upward_post_inbound_override(
            batch,
            self.pastor,
            pending_count=1,
            label="church remittance payment(s)",
        )
        from transactions.models import FinancialAuditLog

        self.assertTrue(
            FinancialAuditLog.objects.filter(
                church=self.church,
                details__upward_post_inbound_override=True,
            ).exists()
        )

    def test_district_post_blocked_until_church_receipt_confirmed(self):
        from types import SimpleNamespace

        from remittance.inbound_receipt import assert_district_ready_for_upward_post

        today = timezone.now().date()
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("50.00"),
            payment_account_type="BANK",
        )
        approve_transaction(txn, self.pastor)
        remit = record_district_remittance(
            church=self.church,
            created_by=self.treasurer,
            amount=Decimal("0.00"),
            payment_account_type="BANK",
            month_date=today,
        )
        with self.captureOnCommitCallbacks(execute=True):
            approve_transaction(remit, self.pastor)
        batch = SimpleNamespace(
            from_unit_type="DISTRICT",
            to_unit_type="CONFERENCE",
            from_unit_id=self.church.district_id,
            period_start=today.replace(day=1),
            period_end=today,
        )
        with self.assertRaises(RemittancePolicyError):
            assert_district_ready_for_upward_post(batch)

    def test_draft_settlement_does_not_block_bank_remittance(self):
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            tithe_amount=Decimal("60.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="TITHE",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        remit = record_district_remittance(
            church=self.church,
            created_by=self.pastor,
            amount=Decimal("0.00"),
            month_date=today,
        )
        self.assertEqual(remit.transaction_type, "TRANSFER")

    def test_policy_create_redirects_to_index(self):
        from accounts.mfa import SESSION_MFA_VERIFIED
        from django.test import Client
        from django.urls import reverse
        from permissions.org_scope import OrgScopeLevel, apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        conference = self.church.district.zone.conference
        admin = User.objects.create_user(
            username="policy_admin",
            password="pass12345",
            role=UserRole.CONFERENCE_ADMIN,
            church=self.church,
        )
        apply_org_scope(
            admin,
            role=UserRole.CONFERENCE_ADMIN,
            scope_level=OrgScopeLevel.CONFERENCE,
            conference=conference,
            church=self.church,
        )
        admin.save()
        client = Client()
        self.assertTrue(client.login(username="policy_admin", password="pass12345"))
        session = client.session
        session["current_church_id"] = str(self.church.id)
        session[SESSION_MFA_VERIFIED] = True
        session.save()
        response = client.post(
            reverse("remittance:policy_create"),
            {
                "offering_type": "TITHE",
                "application_scope": "GROSS_COLLECTION",
                "unit_type": "CHURCH",
                "unit_id": str(self.church.pk),
                "retain_percent": "0",
                "remit_percent": "100",
                "effective_from": timezone.localdate().isoformat(),
                "is_active": "on",
                "notes": "Save should not 500",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("remittance:index")))

    def test_welfare_register_toggles_single_form(self):
        from accounts.mfa import SESSION_MFA_VERIFIED
        from django.test import Client
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        client = Client()
        self.assertTrue(client.login(username="treasury", password="pass12345"))
        session = client.session
        session["current_church_id"] = str(self.church.id)
        session[SESSION_MFA_VERIFIED] = True
        session.save()
        contrib = client.get(reverse("remittance:welfare"))
        self.assertEqual(contrib.status_code, 200)
        self.assertContains(contrib, "Record Contribution")
        self.assertContains(contrib, "Post Contribution")
        self.assertNotContains(contrib, "Submit Case")
        assist = client.get(reverse("remittance:welfare"), {"form": "assist"})
        self.assertEqual(assist.status_code, 200)
        self.assertContains(assist, "Request Assistance")
        self.assertContains(assist, "Submit Case")
        self.assertNotContains(assist, "Post Contribution")

    def test_settlement_period_pack_scoped_and_exportable(self):
        from accounts.mfa import SESSION_MFA_VERIFIED
        from django.test import Client
        from permissions.services import ensure_permission_matrix
        from remittance.period_pack import build_settlement_period_pack
        from reports.models import ReportAccessAuditLog
        from reports.registry import REPORT_CATALOG
        from reports.services import user_may_access_report

        ensure_permission_matrix()
        txn = record_receipt(
            church=self.church,
            created_by=self.treasurer,
            combined_amount=Decimal("100.00"),
        )
        approve_transaction(txn, self.pastor)
        today = timezone.now().date()
        batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=self.church.pk,
            offering_type="COMBINED",
            period_start=today.replace(day=1),
            period_end=today,
            user=self.treasurer,
            church=self.church,
        )
        post_settlement_batch(batch, self.pastor)
        remit = record_district_remittance(
            church=self.church,
            created_by=self.treasurer,
            amount=Decimal("0.00"),
            month_date=today,
        )
        approve_transaction(remit, self.pastor)

        other_conf = Conference.objects.create(name="Other Conf Pack", code="OCP")
        other_zone = Zone.objects.create(name="Other Zone Pack", code="OZP", conference=other_conf)
        other_dist = District.objects.create(name="Other Dist Pack", code="ODP", zone=other_zone)
        other_church = Church.objects.create(name="Other Church Pack", code="OHP", district=other_dist)
        other_treasurer = User.objects.create_user(
            username="other_pack_treasury",
            password="pass12345",
            role="TREASURY",
            church=other_church,
        )
        other_pastor = User.objects.create_user(
            username="other_pack_pastor",
            password="pass12345",
            role="LOCAL_PASTOR",
            church=other_church,
        )
        open_working_day(other_church, timezone.localdate(), other_pastor)
        other_txn = record_receipt(
            church=other_church,
            created_by=other_treasurer,
            combined_amount=Decimal("80.00"),
        )
        approve_transaction(other_txn, other_pastor)
        other_batch = create_settlement_draft(
            from_unit_type="CHURCH",
            from_unit_id=other_church.pk,
            offering_type="COMBINED",
            period_start=today.replace(day=1),
            period_end=today,
            user=other_treasurer,
            church=other_church,
        )
        post_settlement_batch(other_batch, other_pastor)

        pack = build_settlement_period_pack(
            start=today.replace(day=1),
            end=today,
            churches=[self.church],
        )
        self.assertEqual(pack["summary"]["posted_batches"], 1)
        self.assertGreaterEqual(pack["summary"]["linked_journals"], 1)
        self.assertGreaterEqual(pack["summary"]["remittance_payments"], 1)
        blob = " ".join(str(cell) for row in pack["rows"] for cell in row)
        self.assertNotIn(other_church.name, blob)
        self.assertIn("settlement_register", REPORT_CATALOG)
        self.assertTrue(
            user_may_access_report(self.treasurer, "settlement_register", active_church=self.church)
        )

        client = Client()
        self.assertTrue(client.login(username="treasury", password="pass12345"))
        session = client.session
        session["current_church_id"] = str(self.church.id)
        session[SESSION_MFA_VERIFIED] = True
        session.save()
        html = client.get(
            reverse("remittance:settlement_pack"),
            {"start": today.replace(day=1).isoformat(), "end": today.isoformat()},
        )
        self.assertEqual(html.status_code, 200)
        self.assertContains(html, "Settlement Register")
        self.assertContains(html, "Posted batches")
        desk = client.get(reverse("remittance:settlements"))
        self.assertEqual(desk.status_code, 200)
        self.assertContains(desk, "Period pack")
        self.assertContains(desk, "remittance-flow-legend")
        self.assertContains(desk, "Ledger · no cash movement")
        self.assertContains(desk, "Ledger reclass")
        before = ReportAccessAuditLog.objects.filter(
            report_key="settlement_register",
            action=ReportAccessAuditLog.ACTION_EXPORT,
        ).count()
        csv = client.get(
            reverse("remittance:settlement_pack"),
            {
                "start": today.replace(day=1).isoformat(),
                "end": today.isoformat(),
                "export": "csv",
            },
        )
        self.assertEqual(csv.status_code, 200)
        self.assertEqual(
            ReportAccessAuditLog.objects.filter(
                report_key="settlement_register",
                action=ReportAccessAuditLog.ACTION_EXPORT,
            ).count(),
            before + 1,
        )

    def test_settlement_period_pack_denied_without_view(self):
        from accounts.mfa import SESSION_MFA_VERIFIED
        from django.test import Client

        User.objects.create_user(
            username="member_pack",
            password="pass12345",
            role="MEMBER",
            church=self.church,
        )
        client = Client()
        self.assertTrue(client.login(username="member_pack", password="pass12345"))
        session = client.session
        session["current_church_id"] = str(self.church.id)
        session[SESSION_MFA_VERIFIED] = True
        session.save()
        response = client.get(reverse("remittance:settlement_pack"))
        self.assertEqual(response.status_code, 403)

