"""Tests for accounting reports."""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.utils import timezone

from organization.models import Church, Conference, District, Zone
from permissions.roles import UserRole
from reports.services import build_report
from transactions.models import Account, Transaction, TransactionLine
from transactions.services import validate_transaction_balance

User = get_user_model()


class AccountingReportTests(TestCase):
    def setUp(self):
        conf = Conference.objects.create(name="C", code="C1")
        zone = Zone.objects.create(name="Z", code="Z1", conference=conf)
        district = District.objects.create(name="D", code="D1", zone=zone)
        self.church = Church.objects.create(name="Ch", code="CH1", district=district)
        self.treasury = User.objects.create_user(
            username="treasury_r",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        cash = Account.objects.filter(church=self.church, account_type="CASH").first()
        if not cash:
            cash = Account.objects.create(name="Cash", account_type="CASH", church=self.church)
        income = Account.objects.filter(church=self.church, account_type="INCOME").first()
        if not income:
            income = Account.objects.create(name="Income", account_type="INCOME", church=self.church)
        txn = Transaction.objects.create(
            transaction_type="RECEIPT",
            church=self.church,
            created_by=self.treasury,
            description="Seed receipt",
            approval_status="APPROVED",
        )
        TransactionLine.objects.create(transaction=txn, account=cash, amount=Decimal("100.00"))
        TransactionLine.objects.create(transaction=txn, account=income, amount=Decimal("-100.00"))
        validate_transaction_balance(txn)
        self.factory = RequestFactory()

    def _request(self):
        request = self.factory.get("/")
        request.user = self.treasury
        return request

    def test_trial_balance_balanced(self):
        data = build_report("trial_balance", self._request(), period="monthly")
        self.assertIn("document", data)
        self.assertIn("scope_label", data["document"])
        self.assertEqual(data["title"], "Trial Balance")
        self.assertEqual(data["summary"]["total_debit"], data["summary"]["total_credit"])
        self.assertTrue(data["statement"]["balanced"])
        self.assertTrue(data["statement"]["sections"])

    def test_trial_balance_omits_zero_net_accounts(self):
        cash = Account.objects.filter(church=self.church, account_type="CASH").first()
        parking = Account.objects.create(
            name="Zero Holding",
            account_type="INCOME",
            church=self.church,
        )
        inbound = Transaction.objects.create(
            transaction_type="RECEIPT",
            church=self.church,
            created_by=self.treasury,
            description="Temporary holding in",
            approval_status="APPROVED",
        )
        TransactionLine.objects.create(transaction=inbound, account=cash, amount=Decimal("50.00"))
        TransactionLine.objects.create(transaction=inbound, account=parking, amount=Decimal("-50.00"))
        validate_transaction_balance(inbound)
        outbound = Transaction.objects.create(
            transaction_type="TRANSFER",
            church=self.church,
            created_by=self.treasury,
            description="Temporary holding out",
            approval_status="APPROVED",
        )
        TransactionLine.objects.create(transaction=outbound, account=parking, amount=Decimal("50.00"))
        TransactionLine.objects.create(transaction=outbound, account=cash, amount=Decimal("-50.00"))
        validate_transaction_balance(outbound)

        data = build_report("trial_balance", self._request(), period="monthly")
        names = [row[1] for row in data["rows"] if row[1] != "TOTAL"]
        self.assertNotIn("Zero Holding", names)
        self.assertIn(cash.name, names)
        self.assertEqual(data["summary"]["total_debit"], data["summary"]["total_credit"])
        self.assertEqual(data["summary"]["total_debit"], Decimal("100.00"))

        shown = build_report(
            "trial_balance",
            self._request(),
            period="monthly",
            show_zeros=True,
        )
        shown_names = [row[1] for row in shown["rows"] if row[1] != "TOTAL"]
        self.assertIn("Zero Holding", shown_names)
        self.assertEqual(shown["summary"]["total_debit"], Decimal("100.00"))
        self.assertTrue(shown["show_zeros"])

    def test_balance_sheet_builds(self):
        data = build_report("balance_sheet", self._request(), period="monthly")
        self.assertEqual(data["title"], "Balance Sheet")
        self.assertTrue(len(data["rows"]) >= 1)
        titles = [section["title"] for section in data["statement"]["sections"]]
        self.assertEqual(titles, ["Assets", "Liabilities", "Funds & Equity"])

    def test_income_statement_builds(self):
        data = build_report("income_statement", self._request(), period="monthly")
        self.assertEqual(data["title"], "Income Statement")
        self.assertIn("income", data["summary"])
        self.assertEqual(len(data["statement"]["sections"]), 2)
        self.assertEqual(data["statement"]["kpis"][0]["value"], data["summary"]["income"])
        pl = data.get("profit_loss_grid") or {}
        self.assertEqual(pl.get("title"), "Monthly receipts and expense (posted books)")
        self.assertIn("operating_rows", pl)

    def test_profit_loss_grid_shows_welfare_under_fund_receipts(self):
        from reports.profit_loss_grid import build_profit_loss_grid

        welfare = Account.objects.filter(church=self.church, account_type="WELFARE_FUND").first()
        if not welfare:
            welfare = Account.objects.create(
                name="Welfare Fund",
                account_type="WELFARE_FUND",
                church=self.church,
            )
        cash = Account.objects.filter(church=self.church, account_type="CASH").first()
        biz = timezone.localdate()
        txn = Transaction.objects.create(
            transaction_type="RECEIPT",
            church=self.church,
            created_by=self.treasury,
            description="Welfare offering",
            date=biz,
            approval_status="APPROVED",
        )
        TransactionLine.objects.create(transaction=txn, account=cash, amount=Decimal("40.00"))
        TransactionLine.objects.create(transaction=txn, account=welfare, amount=Decimal("-40.00"))
        validate_transaction_balance(txn)

        churches = Church.objects.filter(pk=self.church.pk)
        start = biz.replace(day=1)
        grid = build_profit_loss_grid(churches, start, biz)
        fund_names = [row["account_name"] for row in grid["fund_rows"]]
        self.assertIn(welfare.name, fund_names)
        welfare_row = next(r for r in grid["fund_rows"] if r["account_name"] == welfare.name)
        self.assertEqual(welfare_row["total"], Decimal("40.00"))
        self.assertEqual(grid["grand_fund"], Decimal("40.00"))
        self.assertNotIn(welfare.name, [r["account_name"] for r in grid["operating_rows"]])

    def test_profit_loss_grid_nets_income_adjustment_across_months(self):
        from reports.profit_loss_grid import build_profit_loss_grid

        wm, _ = Account.objects.get_or_create(
            church=self.church,
            name="WM Test Offering",
            defaults={"account_type": "INCOME"},
        )
        cash = Account.objects.filter(church=self.church, account_type="CASH").first()
        year = timezone.localdate().year
        sep = date(year, 9, 15)
        dec = date(year, 12, 10)
        receipt = Transaction.objects.create(
            transaction_type="RECEIPT",
            church=self.church,
            created_by=self.treasury,
            description="WM offering",
            date=sep,
            approval_status="APPROVED",
        )
        TransactionLine.objects.create(
            transaction=receipt, account=cash, amount=Decimal("20.00")
        )
        TransactionLine.objects.create(
            transaction=receipt, account=wm, amount=Decimal("-20.00")
        )
        validate_transaction_balance(receipt)
        adjustment = Transaction.objects.create(
            transaction_type="ADJUSTMENT",
            church=self.church,
            created_by=self.treasury,
            description="Correct WM offering",
            date=dec,
            approval_status="APPROVED",
        )
        TransactionLine.objects.create(
            transaction=adjustment, account=wm, amount=Decimal("10.00")
        )
        TransactionLine.objects.create(
            transaction=adjustment, account=cash, amount=Decimal("-10.00")
        )
        validate_transaction_balance(adjustment)

        churches = Church.objects.filter(pk=self.church.pk)
        start = date(year, 1, 1)
        end = date(year, 12, 31)
        grid = build_profit_loss_grid(churches, start, end)
        wm_row = next(
            r for r in grid["operating_rows"] if r["account_name"] == wm.name
        )
        col_keys = [c["key"] for c in grid["columns"]]
        sep_idx = col_keys.index(f"{year}-09")
        dec_idx = col_keys.index(f"{year}-12")
        self.assertEqual(wm_row["cells"][sep_idx], Decimal("20.00"))
        self.assertEqual(wm_row["cells"][dec_idx], Decimal("-10.00"))
        self.assertEqual(wm_row["total"], Decimal("10.00"))

    def test_cash_position_builds(self):
        data = build_report("cash_position", self._request(), period="monthly")
        self.assertEqual(data["summary"]["total"], Decimal("100.00"))

    def test_end_of_year_detailed_composes_sections(self):
        data = build_report("end_of_year_detailed", self._request(), period="annual")
        self.assertEqual(data["title"], "End of Year Detailed Report")
        self.assertGreaterEqual(len(data["statement"]["sections"]), 8)
        titles = [s["title"] for s in data["statement"]["sections"]]
        self.assertTrue(any("Monthly giving" in t for t in titles))
        self.assertTrue(any("Membership" in t for t in titles))
        self.assertIn("footer_totals", data["statement"])
        self.assertTrue(data["chart"]["labels"])

    def test_general_ledger_lists_each_line_with_narration(self):
        data = build_report("general_ledger", self._request(), period="monthly")
        self.assertEqual(data["title"], "Detailed Financial Report")
        self.assertEqual(data["summary"]["journal_count"], 1)
        self.assertEqual(data["summary"]["line_count"], 2)
        self.assertEqual(data["summary"]["total_debit"], data["summary"]["total_credit"])
        narrations = [row[4] for row in data["rows"]]
        self.assertTrue(all(n == "Seed receipt" for n in narrations))
        self.assertEqual(len(data["ledger"]["journals"]), 1)
        self.assertEqual(data["ledger"]["journals"][0]["narration"], "Seed receipt")
        self.assertEqual(len(data["ledger"]["journals"][0]["lines"]), 2)

    def test_general_ledger_excludes_other_church_and_pending(self):
        other = Church.objects.create(
            name="Other",
            code="CH2",
            district=self.church.district,
        )
        cash = Account.objects.filter(church=other, account_type="CASH").first()
        if not cash:
            cash = Account.objects.create(name="Cash", account_type="CASH", church=other)
        income = Account.objects.filter(church=other, account_type="INCOME").first()
        if not income:
            income = Account.objects.create(name="Income", account_type="INCOME", church=other)
        foreign = Transaction.objects.create(
            transaction_type="RECEIPT",
            church=other,
            created_by=self.treasury,
            description="Foreign receipt",
            approval_status="APPROVED",
        )
        TransactionLine.objects.create(transaction=foreign, account=cash, amount=Decimal("50.00"))
        TransactionLine.objects.create(transaction=foreign, account=income, amount=Decimal("-50.00"))
        pending = Transaction.objects.create(
            transaction_type="EXPENSE",
            church=self.church,
            created_by=self.treasury,
            description="Pending expense",
            approval_status="PENDING",
        )
        own_cash = Account.objects.filter(church=self.church, account_type="CASH").first()
        own_income = Account.objects.filter(church=self.church, account_type="INCOME").first()
        TransactionLine.objects.create(transaction=pending, account=own_cash, amount=Decimal("-10.00"))
        TransactionLine.objects.create(transaction=pending, account=own_income, amount=Decimal("10.00"))

        data = build_report("general_ledger", self._request(), period="monthly")
        narrations = [row[4] for row in data["rows"]]
        self.assertIn("Seed receipt", narrations)
        self.assertNotIn("Foreign receipt", narrations)
        self.assertNotIn("Pending expense", narrations)
