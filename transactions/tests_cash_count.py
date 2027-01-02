"""Cash count control records — tenancy, permissions, book snapshot."""

from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserRole
from organization.models import Church, Conference, District, Zone
from transactions.models import Account, CashCount, Transaction, TransactionLine
from transactions.services import create_default_accounts, open_working_day, record_cash_count
from transactions.treasury import get_cash_position


class CashCountTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        conf = Conference.objects.create(code="CC", name="C Conf")
        zone = Zone.objects.create(conference=conf, code="CZ", name="C Zone")
        dist = District.objects.create(zone=zone, code="CD", name="C Dist")
        cls.church = Church.objects.create(district=dist, code="CCH", name="Count Church")
        cls.other = Church.objects.create(district=dist, code="OCH", name="Other Count")
        create_default_accounts(cls.church)
        create_default_accounts(cls.other)
        cls.treasury = cls._user("count_treasurer", UserRole.TREASURY, cls.church)
        cls.other_user = cls._user("count_other", UserRole.TREASURY, cls.other)
        cls.board = cls._user("count_board", UserRole.BOARD_MEMBER, cls.church)
        open_working_day(cls.church, timezone.localdate(), cls.treasury)
        cash = Account.objects.get(church=cls.church, name="Cash")
        income = Account.objects.get(church=cls.church, name="General Income")
        trx = Transaction.objects.create(
            transaction_type="RECEIPT",
            church=cls.church,
            created_by=cls.treasury,
            description="Till seed",
            date=timezone.localdate(),
            approval_status="APPROVED",
            approved_by=cls.treasury,
            approved_at=timezone.now(),
        )
        TransactionLine.objects.create(transaction=trx, account=cash, amount=Decimal("80.00"))
        TransactionLine.objects.create(transaction=trx, account=income, amount=Decimal("-80.00"))

    @staticmethod
    def _user(username, role, church):
        from django.contrib.auth import get_user_model

        return get_user_model().objects.create_user(
            username=username,
            password="pass12345",
            role=role,
            church=church,
        )

    def test_record_computes_variance_from_books(self):
        rec = record_cash_count(
            self.church,
            self.treasury,
            count_date=timezone.localdate(),
            counted_cash=Decimal("75.00"),
            counted_petty_cash=Decimal("0.00"),
        )
        self.assertEqual(rec.book_cash, Decimal("80.00"))
        self.assertEqual(rec.variance_cash, Decimal("-5.00"))
        self.assertFalse(rec.is_balanced)

    def test_as_of_excludes_later_journals(self):
        cash = Account.objects.get(church=self.church, name="Cash")
        income = Account.objects.get(church=self.church, name="General Income")
        later = timezone.localdate() + timedelta(days=1)
        trx = Transaction.objects.create(
            transaction_type="RECEIPT",
            church=self.church,
            created_by=self.treasury,
            description="Next day",
            date=later,
            approval_status="APPROVED",
            approved_by=self.treasury,
            approved_at=timezone.now(),
        )
        TransactionLine.objects.create(transaction=trx, account=cash, amount=Decimal("20.00"))
        TransactionLine.objects.create(transaction=trx, account=income, amount=Decimal("-20.00"))
        today = get_cash_position(self.church, as_of=timezone.localdate())
        all_time = get_cash_position(self.church)
        self.assertEqual(today["cash"], Decimal("80.00"))
        self.assertEqual(all_time["cash"], Decimal("100.00"))

    def test_list_is_church_scoped(self):
        record_cash_count(
            self.church,
            self.treasury,
            count_date=timezone.localdate(),
            counted_cash=Decimal("80.00"),
        )
        record_cash_count(
            self.other,
            self.other_user,
            count_date=timezone.localdate(),
            counted_cash=Decimal("10.00"),
        )
        self.client.force_login(self.treasury)
        response = self.client.get(reverse("transactions:cash_count_list"))
        self.assertEqual(response.status_code, 200)
        ids = {row.pk for row in response.context["counts"]}
        self.assertEqual(len(ids), 1)
        self.assertEqual(CashCount.objects.get(pk=next(iter(ids))).church, self.church)

    def test_board_member_cannot_record(self):
        self.client.force_login(self.board)
        response = self.client.get(reverse("transactions:cash_count_create"))
        self.assertEqual(response.status_code, 403)

    def test_treasury_can_post_balanced_count(self):
        self.client.force_login(self.treasury)
        response = self.client.post(
            reverse("transactions:cash_count_create"),
            {
                "count_date": date.today().isoformat(),
                "counted_cash": "80.00",
                "counted_petty_cash": "0.00",
            },
        )
        self.assertEqual(response.status_code, 302)
        rec = CashCount.objects.get(church=self.church)
        self.assertTrue(rec.is_balanced)
        self.assertEqual(rec.counted_by, self.treasury)
