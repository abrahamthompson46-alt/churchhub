"""Navigation must not advertise URLs the user cannot open."""

from django.contrib.auth import get_user_model
from django.test import TestCase

from church_system.navigation import get_main_navigation
from organization.models import Church, Conference, District, Zone
from permissions.roles import UserRole
from permissions.services import ensure_permission_matrix
from sitecontrol.models import Denomination

User = get_user_model()


def _finance_labels(nav):
    finance = next(item for item in nav if item.get("id") == "finance")
    return [i["label"] for s in finance["sections"] for i in s["items"]]


def _home_labels(nav):
    home = next(item for item in nav if item.get("id") == "home")
    return [i["label"] for i in home["sections"][0]["items"]]


class NavigationPermissionAlignmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_permission_matrix()
        cls.denom = Denomination.objects.create(code="navp", name="Nav Perms", is_active=True)
        conf = Conference.objects.create(code="NVPC", name="Nav Conf", denomination=cls.denom)
        zone = Zone.objects.create(conference=conf, code="NVPZ", name="Nav Zone")
        dist = District.objects.create(zone=zone, code="NVPD", name="Nav Dist")
        cls.church = Church.objects.create(district=dist, code="NVPCH", name="Nav Church")
        cls.treasurer = User.objects.create_user(
            username="nav_treas",
            password="pass12345",
            role=UserRole.TREASURY,
            church=cls.church,
        )
        cls.secretary = User.objects.create_user(
            username="nav_sec",
            password="pass12345",
            role=UserRole.SECRETARY,
            church=cls.church,
        )
        cls.member = User.objects.create_user(
            username="nav_mem",
            password="pass12345",
            role=UserRole.MEMBER,
            church=cls.church,
        )

    def test_secretary_does_not_see_remittance_payment(self):
        nav = get_main_navigation(self.secretary, active_church=self.church)
        labels = _finance_labels(nav)
        self.assertNotIn("Remittance Payment", labels)

    def test_secretary_does_not_see_record_receipt_or_expense(self):
        from permissions.checks import can_manage_expenses, can_manage_receipts

        self.assertFalse(can_manage_receipts(self.secretary))
        self.assertFalse(can_manage_expenses(self.secretary))
        nav = get_main_navigation(self.secretary, active_church=self.church)
        labels = _finance_labels(nav)
        self.assertNotIn("Record Receipt", labels)
        self.assertNotIn("Record Expense", labels)

    def test_treasurer_sees_remittance_payment(self):
        nav = get_main_navigation(self.treasurer, active_church=self.church)
        labels = _finance_labels(nav)
        self.assertIn("Remittance Payment", labels)

    def test_member_has_no_work_inbox_in_nav(self):
        nav = get_main_navigation(self.member, active_church=self.church)
        for menu in nav:
            for section in menu.get("sections") or []:
                labels = [i["label"] for i in section.get("items") or []]
                self.assertNotIn("Work inbox", labels)

    def test_home_submenu_includes_notifications(self):
        nav = get_main_navigation(self.treasurer, active_church=self.church)
        labels = _home_labels(nav)
        self.assertIn("Notifications", labels)

    def test_staff_home_includes_work_inbox_when_allowed(self):
        pastor = User.objects.create_user(
            username="nav_pastor",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=self.church,
        )
        nav = get_main_navigation(pastor, active_church=self.church)
        labels = _home_labels(nav)
        self.assertIn("Work inbox", labels)