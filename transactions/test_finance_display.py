"""Tests for finance_display helpers."""

from decimal import Decimal

from django.test import SimpleTestCase

from transactions.finance_display import credit_normal_net_display, period_activity_display


class FinanceDisplayTests(SimpleTestCase):
    def test_income_credit_receipt_shows_positive(self):
        self.assertEqual(period_activity_display("INCOME", Decimal("-20.00")), Decimal("20.00"))

    def test_income_debit_adjustment_shows_negative(self):
        self.assertEqual(period_activity_display("INCOME", Decimal("10.00")), Decimal("-10.00"))

    def test_expense_debit_positive(self):
        self.assertEqual(period_activity_display("EXPENSE", Decimal("50.00")), Decimal("50.00"))

    def test_credit_normal_net_display_matches_income_rule(self):
        self.assertEqual(credit_normal_net_display(Decimal("-90.00")), Decimal("90.00"))
        self.assertEqual(credit_normal_net_display(Decimal("10.00")), Decimal("-10.00"))