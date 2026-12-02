"""Tests for dashboard services and views."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserRole
from dashboard.models import Notification
from dashboard.metrics import pct_change
from dashboard.services import (
    filter_action_queue_for_control_center,
    get_action_queue,
    get_alerts,
    get_dashboard_role,
    get_executive_kpis,
    get_financial_summary,
    get_hierarchy_rollup,
    get_quick_actions,
    get_role_focus,
    notify_user,
)
from dashboard.utils import safe_internal_redirect
from organization.models import Church, Conference, District, Zone
from sitecontrol.denomination_services import ensure_builtin_denominations
from sitecontrol.models import Denomination
from transactions.models import MonthlyCutoff
from transactions.services import approve_transaction, open_working_day, record_receipt

User = get_user_model()


class DashboardTestMixin:
    @classmethod
    def setUpTestData(cls):
        cls.denomination = Denomination.objects.create(
            code="dash-t1", name="Dashboard Test Denom", is_active=True
        )
        cls.conference = Conference.objects.create(
            code="T1", name="Test Conference", denomination=cls.denomination
        )
        cls.zone = Zone.objects.create(conference=cls.conference, code="Z1", name="Test Zone")
        cls.district = District.objects.create(zone=cls.zone, code="D1", name="Test District")
        cls.church = Church.objects.create(district=cls.district, code="C1", name="Test Church")


class SafeRedirectTests(TestCase):
    def test_allows_relative_path(self):
        self.assertEqual(safe_internal_redirect("/members/", "/"), "/members/")

    def test_blocks_open_redirect(self):
        self.assertEqual(safe_internal_redirect("https://evil.example/", "/safe/"), "/safe/")
        self.assertEqual(safe_internal_redirect("//evil.example/", "/safe/"), "/safe/")
        self.assertEqual(safe_internal_redirect("", "/safe/"), "/safe/")


class ServiceTests(DashboardTestMixin, TestCase):
    def test_notify_user_creates_notification(self):
        user = User.objects.create_user(
            username="u1", password="pass12345", role=UserRole.MEMBER, church=self.church
        )
        n = notify_user(user, "Test", "Hello world", category="INFO")
        self.assertIsNotNone(n)
        self.assertEqual(Notification.objects.filter(user=user).count(), 1)

    def test_notify_user_coalesces_unread_event_key(self):
        user = User.objects.create_user(
            username="u_coalesce", password="pass12345", role=UserRole.MEMBER, church=self.church
        )
        first = notify_user(
            user,
            "Payable",
            "1005 due",
            category="FINANCE",
            severity="WARNING",
            event_key="remittance.outstanding.c1",
        )
        second = notify_user(
            user,
            "Payable",
            "1100 due",
            category="FINANCE",
            severity="WARNING",
            event_key="remittance.outstanding.c1",
        )
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Notification.objects.filter(user=user).count(), 1)
        second.refresh_from_db()
        self.assertEqual(second.occurrence_count, 2)
        self.assertEqual(second.message, "1100 due")

    def test_dashboard_role_treasury(self):
        user = User.objects.create_user(
            username="t1", password="pass12345", role=UserRole.TREASURY, church=self.church
        )
        self.assertEqual(get_dashboard_role(user), "treasury")

    def test_dashboard_role_secretary(self):
        user = User.objects.create_user(
            username="s1", password="pass12345", role=UserRole.SECRETARY, church=self.church
        )
        self.assertEqual(get_dashboard_role(user), "secretary")

    def test_secretary_role_even_with_manage_finances(self):
        """SECRETARY identity wins over manage_finances permission."""
        user = User.objects.create_user(
            username="s_fin", password="pass12345", role=UserRole.SECRETARY, church=self.church
        )
        self.assertEqual(get_dashboard_role(user), "secretary")
        self.assertNotEqual(get_dashboard_role(user), "finance")

    def test_local_pastor_is_leadership(self):
        user = User.objects.create_user(
            username="pastor1", password="pass12345", role=UserRole.LOCAL_PASTOR, church=self.church
        )
        self.assertEqual(get_dashboard_role(user), "leadership")

    def test_district_pastor_is_district_overseer(self):
        user = User.objects.create_user(
            username="dp1", password="pass12345", role=UserRole.DISTRICT_PASTOR, church=self.church
        )
        self.assertEqual(get_dashboard_role(user), "district_overseer")
        focus = get_role_focus("district_overseer")
        self.assertIn("District", focus["headline"])

    def test_monthly_cutoff_total_uses_payable_types(self):
        treasury = User.objects.create_user(
            username="t_kpi", password="pass12345", role=UserRole.TREASURY, church=self.church
        )
        pastor = User.objects.create_user(
            username="p_kpi", password="pass12345", role=UserRole.LOCAL_PASTOR, church=self.church
        )
        open_working_day(self.church, timezone.localdate(), pastor)
        txn = record_receipt(
            church=self.church,
            created_by=treasury,
            tithe_amount=Decimal("100.00"),
            combined_amount=Decimal("50.00"),
            income_amount=Decimal("10.00"),
        )
        approve_transaction(txn, pastor)

        factory = RequestFactory()
        request = factory.get("/")
        request.user = treasury
        request.session = {"current_church_id": str(self.church.id)}

        # Avoid creating MonthlyCutoff so KPI computes from payable lines
        MonthlyCutoff.objects.filter(church=self.church).delete()
        summary = get_financial_summary(request)
        # Tithe remittance payable 100 + combined remittance payable 25 (50% of 50)
        self.assertEqual(summary["monthly_cutoff_total"], Decimal("125.00"))
        self.assertEqual(summary["tithe_total"], Decimal("100.00"))
        self.assertEqual(summary["combined_total"], Decimal("50.00"))
        self.assertEqual(summary["kpi_period_label"], "Month to date")
        self.assertEqual(summary["cutoff_metric_label"], "Remittance payable (MTD)")

        kpis = get_executive_kpis(
            request,
            treasury,
            church_ids=[self.church.id],
            active_church=self.church,
        )
        self.assertEqual(kpis["mtd_remittance_payable"], summary["monthly_cutoff_total"])
        self.assertEqual(kpis["mtd_tithe"], summary["tithe_total"])
        self.assertEqual(kpis["mtd_combined"], summary["combined_total"])
        # Combined 50 → 25 retain + generic income 10.
        self.assertEqual(kpis["mtd_income"], Decimal("35.00"))
        self.assertEqual(kpis["mtd_net"], Decimal("35.00"))
        self.assertEqual(summary["church_income_total"], Decimal("35.00"))

        stale = MonthlyCutoff.objects.create(
            church=self.church,
            month=timezone.localdate().replace(day=1),
            total_tithe=Decimal("0"),
            total_combined=Decimal("0"),
        )
        self.assertEqual(stale.total_payable, Decimal("0"))
        kpis_after_stale = get_executive_kpis(
            request,
            treasury,
            church_ids=[self.church.id],
            active_church=self.church,
        )
        self.assertEqual(kpis_after_stale["mtd_remittance_payable"], Decimal("125.00"))

    def test_quick_actions_capped_and_no_duplicate_org(self):
        admin = User.objects.create_user(
            username="dashadmin",
            password="pass12345",
            role=UserRole.SUPER_ADMIN,
            church=self.church,
            denomination=self.denomination,
        )
        actions = get_quick_actions(admin)
        labels = [a["label"] for a in actions]
        self.assertLessEqual(len(actions), 6)
        self.assertEqual(labels.count("Organization"), 1)
        self.assertNotIn("Churches", labels)
        self.assertNotIn("Upcoming", labels)

    def test_alerts_use_currency_symbol(self):
        from unittest.mock import MagicMock, patch

        treasury = User.objects.create_user(
            username="alerttreasury",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        factory = RequestFactory()
        request = factory.get("/")
        request.user = treasury
        request.session = {}
        overdue = MagicMock()
        overdue.total_payable = Decimal("1250.50")
        with patch("dashboard.services.get_active_church", return_value=self.church), patch(
            "dashboard.selectors.overdue_cutoff_for_church", return_value=overdue
        ), patch(
            "remittance.services.outstanding_district_remittance_parts",
            return_value={"total": Decimal("1")},
        ), patch(
            "transactions.services.get_working_day_status",
            return_value={"is_open": True},
        ), patch(
            "dashboard.selectors.locked_period_exists", return_value=False
        ), patch(
            "church_system.currency.currency_symbol", return_value="GHS "
        ):
            alerts = get_alerts(request, treasury)
        remittance = [a for a in alerts if "Remittance overdue" in a["text"]]
        self.assertTrue(remittance)
        self.assertIn("GHS ", remittance[0]["text"])
        self.assertNotIn("₵", remittance[0]["text"])

    def test_admins_get_weekly_notice_for_missing_budgets(self):
        from unittest.mock import patch

        from dashboard.models import Notification
        from permissions.org_scope import apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        admin = User.objects.create_user(
            username="budget_admin",
            password="pass12345",
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
        )
        apply_org_scope(
            admin,
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
            district=self.district,
        )
        admin.save()
        factory = RequestFactory()
        request = factory.get("/")
        request.user = admin
        request.session = {}
        with patch("sitecontrol.services.church_has_feature", return_value=True):
            alerts = get_alerts(request, admin)
        gap = [a for a in alerts if "church budget" in a["text"]]
        self.assertEqual(len(gap), 1)
        self.assertTrue(
            Notification.objects.filter(
                user=admin, title="Churches without annual budgets"
            ).exists()
        )
        alerts_again = get_alerts(request, admin)
        self.assertEqual(len([a for a in alerts_again if "church budget" in a["text"]]), 0)
        self.assertEqual(
            Notification.objects.filter(
                user=admin, title="Churches without annual budgets"
            ).count(),
            1,
        )

    def test_budget_gap_collapses_duplicate_unread(self):
        from unittest.mock import patch

        from dashboard.models import Notification
        from permissions.org_scope import apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        admin = User.objects.create_user(
            username="budget_dup",
            password="pass12345",
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
        )
        apply_org_scope(
            admin,
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
            district=self.district,
        )
        admin.save()
        for _ in range(3):
            Notification.objects.create(
                user=admin,
                title="Churches without annual budgets",
                message="old copy",
                category="FINANCE",
                read=False,
            )
        factory = RequestFactory()
        request = factory.get("/")
        request.user = admin
        request.session = {}
        with patch("sitecontrol.services.church_has_feature", return_value=True):
            get_alerts(request, admin)
        self.assertEqual(
            Notification.objects.filter(
                user=admin, title="Churches without annual budgets", read=False
            ).count(),
            1,
        )


class HierarchyScopeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_builtin_denominations()
        cls.sda = Denomination.objects.get(code="sda")
        cls.methodist = Denomination.objects.get(code="methodist")

        conf_sda = Conference.objects.create(name="SDA Dash Conf", code="SDADC", denomination=cls.sda)
        conf_meth = Conference.objects.create(name="Meth Dash Conf", code="METHDC", denomination=cls.methodist)
        z_sda = Zone.objects.create(conference=conf_sda, name="ZS", code="ZS")
        z_meth = Zone.objects.create(conference=conf_meth, name="ZM", code="ZM")
        d_sda = District.objects.create(zone=z_sda, name="District SDA", code="DS")
        d_meth = District.objects.create(zone=z_meth, name="District Meth", code="DM")
        cls.church_sda = Church.objects.create(district=d_sda, name="SDA Dash Church", code="SDC")
        cls.church_meth = Church.objects.create(district=d_meth, name="Meth Dash Church", code="MDC")

    def test_hierarchy_rollup_only_manageable_churches(self):
        go = User.objects.create_user(
            username="go_sda",
            password="pass12345",
            role=UserRole.GENERAL_OVERSEER,
            denomination=self.sda,
        )
        factory = RequestFactory()
        request = factory.get("/")
        request.user = go
        rows = get_hierarchy_rollup(request, go)
        names = {r["district"] for r in rows}
        self.assertIn("District SDA", names)
        self.assertNotIn("District Meth", names)
        self.assertTrue(all("remittance_payable" in r for r in rows))


class NavigationDensityTests(DashboardTestMixin, TestCase):
    def test_home_module_has_no_sticky_tabs(self):
        from church_system.navigation import get_module_tabs

        treasury = User.objects.create_user(
            username="hometabs",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        key, tabs = get_module_tabs(treasury, "dashboard", "dashboard:home", active_church=self.church)
        self.assertIsNone(key)
        self.assertIsNone(tabs)

    def test_finance_tabs_pruned_for_treasury(self):
        from church_system.navigation import get_module_tabs

        treasury = User.objects.create_user(
            username="tabtreasury",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        key, tabs = get_module_tabs(treasury, "ledger", "ledger:entry", active_church=self.church)
        self.assertEqual(key, "finance")
        names = {t["url_name"] for t in tabs}
        self.assertIn("ledger:entry", names)
        self.assertIn("transactions:transaction_list", names)
        self.assertIn("transactions:record_expense", names)
        self.assertNotIn("ledger:accounts", names)
        self.assertNotIn("ledger:categories", names)
        self.assertLessEqual(len(tabs), 5)

    def test_finance_menu_has_landing_and_operation_zones(self):
        from church_system.navigation import get_main_navigation

        treasury = User.objects.create_user(
            username="navtreasury",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        nav = get_main_navigation(treasury, active_church=self.church)
        finance = next(item for item in nav if item.get("id") == "finance")
        self.assertEqual(finance.get("url_name"), "transactions:record_receipt")
        zones = {s.get("zone") for s in finance["sections"]}
        self.assertIn("operations", zones)
        self.assertIn("records", zones)
        op_titles = {s["title"] for s in finance["sections"] if s.get("zone") == "operations"}
        rec_titles = {s["title"] for s in finance["sections"] if s.get("zone") == "records"}
        self.assertIn("Planning & cash", op_titles)
        self.assertIn("Books", rec_titles)

    def test_page_eyebrow_for_finance_pending(self):
        from church_system.navigation import get_module_tabs, get_page_eyebrow

        treasury = User.objects.create_user(
            username="eyebrowtreasury",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        key, tabs = get_module_tabs(
            treasury, "transactions", "transactions:pending_approvals", active_church=self.church
        )
        eyebrow = get_page_eyebrow(key, tabs, "transactions:pending_approvals")
        self.assertEqual(eyebrow["section"], "Finance")
        self.assertEqual(eyebrow["page"], "Pending")

    def test_page_eyebrow_resolves_report_catalog_label(self):
        from church_system.navigation import get_module_tabs, get_page_eyebrow
        from reports.registry import REPORT_CATALOG

        treasury = User.objects.create_user(
            username="eyebrowreport",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        key, tabs = get_module_tabs(
            treasury, "reports", "reports:run", active_church=self.church
        )
        report_key = "end_of_year_detailed"
        eyebrow = get_page_eyebrow(key, tabs, "reports:run", report_key=report_key)
        self.assertEqual(eyebrow["section"], "Reports")
        self.assertEqual(eyebrow["page"], REPORT_CATALOG[report_key]["label"])

    def test_people_tabs_are_six_operational(self):
        from church_system.navigation import get_module_tabs

        pastor = User.objects.create_user(
            username="tabpastor",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=self.church,
        )
        key, tabs = get_module_tabs(pastor, "members", "members:list", active_church=self.church)
        self.assertEqual(key, "people")
        names = [t["url_name"] for t in tabs]
        self.assertEqual(
            names,
            [
                "members:list",
                "members:visitor_list",
                "members:engagement_review",
                "members:care_group_list",
                "meetings:list",
                "members:transfer_list",
            ],
        )

    def test_home_menu_is_overview_inbox_remittance(self):
        from church_system.navigation import get_main_navigation

        admin = User.objects.create_user(
            username="tabadmin",
            password="pass12345",
            role=UserRole.SUPER_ADMIN,
            church=self.church,
        )
        nav = get_main_navigation(admin, active_church=self.church)
        home = next(item for item in nav if item.get("id") == "home")
        labels = [i["label"] for i in home["sections"][0]["items"]]
        self.assertEqual(labels, ["Overview", "Notifications", "Work inbox", "Remittance desk"])
        settings = next(item for item in nav if item.get("id") == "settings")
        control_titles = [s["title"] for s in settings["sections"]]
        self.assertIn("Controls", control_titles)
        self.assertNotIn("Books setup", control_titles)
        self.assertNotIn("Module policies", control_titles)

    def test_approval_cases_live_under_administration_not_finance(self):
        from church_system.navigation import get_main_navigation

        admin = User.objects.create_user(
            username="tabcases",
            password="pass12345",
            role=UserRole.SUPER_ADMIN,
            church=self.church,
        )
        nav = get_main_navigation(admin, active_church=self.church)
        finance = next(item for item in nav if item.get("id") == "finance")
        finance_labels = [i["label"] for s in finance["sections"] for i in s["items"]]
        self.assertIn("Pending Approvals", finance_labels)
        self.assertNotIn("Approval cases", finance_labels)
        settings = next(item for item in nav if item.get("id") == "settings")
        control = next(s for s in settings["sections"] if s["title"] == "Controls")
        control_labels = [i["label"] for i in control["items"]]
        self.assertIn("Approval cases", control_labels)


class ViewTests(DashboardTestMixin, TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from unittest.mock import patch

        from django.test.client import ContextList

        def _safe_store(store, signal, sender, template, context, **kwargs):
            store.setdefault("templates", []).append(template)
            if "context" not in store:
                store["context"] = ContextList()
            store["context"].append(context)

        cls._template_store_patcher = patch(
            "django.test.client.store_rendered_templates",
            _safe_store,
        )
        cls._template_store_patcher.start()

    @classmethod
    def tearDownClass(cls):
        cls._template_store_patcher.stop()
        super().tearDownClass()

    def setUp(self):
        from accounts.mfa import SESSION_MFA_VERIFIED, enable_mfa_for_user, generate_totp_secret
        from sitecontrol.models import SiteSettings

        SiteSettings.objects.update_or_create(
            singleton_id=1,
            defaults={"mfa_required_for_privileged": False},
        )
        self.client = Client()
        self.treasury = User.objects.create_user(
            username="treasury",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        enable_mfa_for_user(self.treasury, generate_totp_secret(), [])
        self._mfa_key = SESSION_MFA_VERIFIED

    def _login(self, username):
        from accounts.mfa import enable_mfa_for_user, generate_totp_secret

        user = User.objects.get(username=username)
        if not getattr(user, "mfa_enabled", False):
            try:
                enable_mfa_for_user(user, generate_totp_secret(), [])
            except Exception:
                pass
        self.client.login(username=username, password="pass12345")
        session = self.client.session
        session[self._mfa_key] = True
        session.save()

    def test_home_requires_login(self):
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 302)

    def test_home_renders_for_treasury(self):
        self._login("treasury")
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Good day")
        self.assertFalse(response.context["suppress_workspace_cash"])
        self.assertLessEqual(len(response.context["quick_actions"]), 3)
        self.assertEqual(response.context["quick_actions_more"], [])
        self.assertNotContains(response, "0 overdue")
        self.assertNotContains(response, "cc-settlement-strip")

    def test_home_remittance_alerts_when_counts_nonzero(self):
        from unittest.mock import patch

        self._login("treasury")
        strip = {
            "overdue": 2,
            "transferred": 1,
            "pending_transfer": 3,
            "settlement_drafts": 0,
            "period_label": "August 2026",
            "cutoff_url": reverse("dashboard:cutoff"),
            "settlements_url": "",
        }
        with patch("dashboard.home_panels.get_settlement_strip", return_value=strip), patch(
            "dashboard.services.get_alerts", return_value=[]
        ):
            response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "2 remittance overdue")
        self.assertContains(response, "3 remittance pending transfer")
        self.assertContains(response, "1 remittance transferred")
        self.assertContains(response, reverse("dashboard:cutoff"))
        self.assertNotContains(response, "cc-settlement-strip")

    def test_home_renders_alerts_banner(self):
        from unittest.mock import patch

        self._login("treasury")
        fake_alerts = [
            {"level": "warning", "text": "2 transaction(s) awaiting approval.", "url_name": "transactions:pending_approvals"},
            {"level": "danger", "text": "Remittance overdue.", "url_name": "dashboard:cutoff"},
            {"level": "info", "text": "Period locked.", "url_name": "transactions:period_list"},
            {"level": "secondary", "text": "Extra alert.", "url_name": "dashboard:home"},
        ]
        with patch("dashboard.services.get_alerts", return_value=fake_alerts):
            response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "awaiting approval")
        self.assertContains(response, "+1 more")

    def test_notification_inbox(self):
        notify_user(self.treasury, "Alert", "Test message")
        self._login("treasury")
        response = self.client.get(reverse("dashboard:notifications"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test message")

    def test_mark_all_read(self):
        notify_user(self.treasury, "A", "One")
        notify_user(self.treasury, "B", "Two")
        self._login("treasury")
        response = self.client.post(reverse("dashboard:notification_mark_all_read"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Notification.objects.filter(user=self.treasury, read=False).count(), 0
        )

    def test_notification_count_api(self):
        notify_user(self.treasury, "A", "One")
        self._login("treasury")
        response = self.client.get(reverse("dashboard:notification_count"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

    def test_cutoff_page(self):
        self._login("treasury")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(reverse("dashboard:cutoff"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Open the working day")
        self.assertContains(response, "Record the bank remittance")

    def test_pending_approvals_renders_page_eyebrow(self):
        self._login("treasury")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(reverse("transactions:pending_approvals"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "page-eyebrow")
        self.assertContains(response, "Finance")
        self.assertContains(response, "Pending")

    def test_work_inbox_for_treasury(self):
        self._login("treasury")
        response = self.client.get(reverse("dashboard:work_inbox"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Work inbox")
        self.assertContains(response, "When the queue is clear")

    def test_work_inbox_forbidden_for_member(self):
        member = User.objects.create_user(
            username="inbox_member",
            password="pass12345",
            role=UserRole.MEMBER,
            church=self.church,
        )
        self._login("inbox_member")
        response = self.client.get(reverse("dashboard:work_inbox"))
        self.assertEqual(response.status_code, 403)

    def test_home_omits_do_next_and_keeps_skip_link(self):
        self._login("treasury")
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Do next")
        self.assertNotContains(response, "When the queue is clear")
        self.assertContains(response, "Skip to content")
        self.assertContains(response, 'id="main-content"')

    def test_cutoff_shows_live_payable_when_snapshot_is_stale(self):
        from django.utils import timezone as tz

        pastor = User.objects.create_user(
            username="cutoff_pastor",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=self.church,
        )
        open_working_day(self.church, tz.localdate(), pastor)
        txn = record_receipt(
            church=self.church,
            created_by=self.treasury,
            tithe_amount=Decimal("1005.00"),
        )
        approve_transaction(txn, pastor)
        month_start = tz.localdate().replace(day=1)
        MonthlyCutoff.objects.update_or_create(
            church=self.church,
            month=month_start,
            defaults={
                "total_tithe": Decimal("0.00"),
                "total_combined": Decimal("0.00"),
                "transferred": True,
            },
        )
        self._login("treasury")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(reverse("dashboard:cutoff"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["monthly_total"], Decimal("1005.00"))
        self.assertGreater(response.context["remaining"], Decimal("0.00"))
        self.assertContains(response, "Marked remitted")
        self.assertContains(response, "Record remittance")

    def test_cutoff_get_does_not_create_monthly_cutoff(self):
        self._login("treasury")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        before = MonthlyCutoff.objects.filter(church=self.church).count()
        response = self.client.get(reverse("dashboard:cutoff"))
        self.assertEqual(response.status_code, 200)
        after = MonthlyCutoff.objects.filter(church=self.church).count()
        self.assertEqual(before, after)

    def test_pending_transfer_banner_ignores_empty_snapshot(self):
        from dateutil.relativedelta import relativedelta

        from dashboard import selectors

        prior = timezone.localdate().replace(day=1) - relativedelta(months=1)
        MonthlyCutoff.objects.create(
            church=self.church,
            month=prior,
            total_tithe=Decimal("0"),
            total_combined=Decimal("0"),
            transferred=False,
        )
        counts = selectors.remittance_scope_strip_counts([self.church.id], prior)
        self.assertEqual(counts["pending_transfer"], 0)

    def test_pending_transfer_requires_gl_balance(self):
        from unittest.mock import patch

        from dateutil.relativedelta import relativedelta

        from dashboard import selectors

        prior = timezone.localdate().replace(day=1) - relativedelta(months=1)
        MonthlyCutoff.objects.create(
            church=self.church,
            month=prior,
            total_tithe=Decimal("500"),
            total_combined=Decimal("0"),
            transferred=False,
        )
        with patch(
            "remittance.services.outstanding_district_remittance_parts",
            return_value={"total": Decimal("0")},
        ):
            counts = selectors.remittance_scope_strip_counts([self.church.id], prior)
        self.assertEqual(counts["pending_transfer"], 0)
        self.assertEqual(counts["overdue"], 1)

    def test_cutoff_honors_month_query_param(self):
        from dateutil.relativedelta import relativedelta

        self._login("treasury")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        prior = timezone.localdate().replace(day=1) - relativedelta(months=1)
        url = f"{reverse('dashboard:cutoff')}?month={prior.isoformat()}"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["desk"]["period_label"], prior.strftime("%B %Y"))

    def test_cutoff_without_finance_forbidden(self):
        member = User.objects.create_user(
            username="member_no_fin",
            password="pass12345",
            role=UserRole.MEMBER,
            church=self.church,
        )
        self._login("member_no_fin")
        response = self.client.get(reverse("dashboard:cutoff"))
        self.assertEqual(response.status_code, 403)

    def test_cutoff_readonly_for_district_treasurer(self):
        from permissions.org_scope import apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        user = User.objects.create_user(
            username="dt_cutoff",
            password="pass12345",
            role=UserRole.DISTRICT_TREASURY,
            church=self.church,
        )
        apply_org_scope(
            user,
            role=UserRole.DISTRICT_TREASURY,
            church=self.church,
            district=self.district,
        )
        user.save()
        self._login("dt_cutoff")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(reverse("dashboard:cutoff"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Remittance desk")
        self.assertFalse(response.context["can_recompute"])
        self.assertFalse(response.context["can_remit"])
        self.assertNotContains(response, "Save cut-off snapshot")
        denied = self.client.post(reverse("dashboard:cutoff"), {"recompute": "1"})
        self.assertEqual(denied.status_code, 403)

    def test_cutoff_shows_cash_vs_reclass_legend(self):
        self._login("treasury")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(reverse("dashboard:cutoff"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "remittance-flow-legend")
        self.assertContains(response, "Cash · bank payment")
        self.assertContains(response, "Ledger · no cash movement")

    def test_cutoff_readonly_for_district_pastor(self):
        from permissions.checks import (
            can_manage_finances,
            can_run_cutoff,
            can_view_dashboard_finance,
        )
        from permissions.org_scope import apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        user = User.objects.create_user(
            username="dp_cutoff",
            password="pass12345",
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
        )
        apply_org_scope(
            user,
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
            district=self.district,
        )
        user.save()
        self.assertTrue(can_view_dashboard_finance(user))
        self.assertFalse(can_manage_finances(user))
        self.assertFalse(can_run_cutoff(user))
        self._login("dp_cutoff")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(reverse("dashboard:cutoff"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Remittance desk")
        self.assertFalse(response.context["can_recompute"])
        before = MonthlyCutoff.objects.filter(church=self.church).count()
        denied = self.client.post(reverse("dashboard:cutoff"), {"recompute": "1"})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(
            MonthlyCutoff.objects.filter(church=self.church).count(),
            before,
        )

    def test_cutoff_ignores_cross_district_church_query(self):
        from permissions.org_scope import apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        other_district = District.objects.create(
            zone=self.zone, code="D2X", name="Other District"
        )
        other_church = Church.objects.create(
            district=other_district, code="C2X", name="Other District Church"
        )
        other_treasury = User.objects.create_user(
            username="other_tx_cutoff",
            password="pass12345",
            role=UserRole.TREASURY,
            church=other_church,
        )
        other_pastor = User.objects.create_user(
            username="other_lp_cutoff",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=other_church,
        )
        open_working_day(other_church, timezone.localdate(), other_pastor)
        txn = record_receipt(
            church=other_church,
            created_by=other_treasury,
            tithe_amount=Decimal("7777.00"),
        )
        approve_transaction(txn, other_pastor)

        user = User.objects.create_user(
            username="dp_cross_cutoff",
            password="pass12345",
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
        )
        apply_org_scope(
            user,
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
            district=self.district,
        )
        user.save()
        self._login("dp_cross_cutoff")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(
            reverse("dashboard:cutoff") + f"?church={other_church.id}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.context["monthly_total"], Decimal("7777.00"))
        desk = response.context["desk"]
        self.assertEqual(desk["cutoff"].church_id, self.church.id)
        self.assertEqual(self.client.session.get("current_church_id"), str(self.church.id))

    def test_cutoff_secretary_snapshot_allowed_via_run_cutoff(self):
        from permissions.checks import can_manage_finances, can_run_cutoff
        from permissions.org_scope import apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        user = User.objects.create_user(
            username="sec_cutoff",
            password="pass12345",
            role=UserRole.SECRETARY,
            church=self.church,
        )
        apply_org_scope(
            user,
            role=UserRole.SECRETARY,
            church=self.church,
        )
        user.save()
        self.assertTrue(can_run_cutoff(user))
        self.assertFalse(can_manage_finances(user))
        self._login("sec_cutoff")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(reverse("dashboard:cutoff"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_recompute"])
        before = MonthlyCutoff.objects.filter(church=self.church).count()
        saved = self.client.post(reverse("dashboard:cutoff"), {"recompute": "1"})
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(
            MonthlyCutoff.objects.filter(church=self.church).count(),
            before + 1,
        )

    def test_switcher_clears_session_with_empty_church(self):
        self._login("treasury")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.post(reverse("dashboard:switch_church"), {"church": ""})
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("current_church_id", self.client.session)

    def test_home_get_does_not_switch_church(self):
        self._login("treasury")
        session = self.client.session
        session["current_church_id"] = str(self.church.id)
        session.save()
        response = self.client.get(reverse("dashboard:home") + "?church=all", follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session.get("current_church_id"), str(self.church.id))

    def test_switch_church_rejects_get(self):
        self._login("treasury")
        response = self.client.get(reverse("dashboard:switch_church") + "?church=")
        self.assertEqual(response.status_code, 405)

    def test_logout_rejects_get(self):
        self._login("treasury")
        response = self.client.get(reverse("dashboard:logout"))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(self.client.session.get("_auth_user_id"))

    def test_logout_post_clears_session(self):
        self._login("treasury")
        response = self.client.post(reverse("dashboard:logout"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        n = notify_user(
            self.treasury,
            "Phish",
            "Click me",
            action_url="https://evil.example/steal",
        )
        self._login("treasury")
        response = self.client.post(
            reverse("dashboard:notification_mark_read", kwargs={"pk": n.pk}),
            {"follow": "1"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("evil.example", response.url)
        self.assertTrue(
            response.url.endswith(reverse("dashboard:notifications"))
            or response.url == reverse("dashboard:notifications")
        )

    def test_notification_follow_allows_internal_path(self):
        n = notify_user(
            self.treasury,
            "Go",
            "Internal",
            action_url="/dashboard/notifications/",
        )
        self._login("treasury")
        response = self.client.post(
            reverse("dashboard:notification_mark_read", kwargs={"pk": n.pk}),
            {"follow": "1"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/dashboard/notifications/")

    def test_notification_open_marks_read_and_redirects(self):
        n = notify_user(
            self.treasury,
            "Open me",
            "Body",
            action_url="/dashboard/notifications/",
        )
        self.assertFalse(n.read)
        self._login("treasury")
        response = self.client.get(reverse("dashboard:notification_open", kwargs={"pk": n.pk}))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/dashboard/notifications/")
        n.refresh_from_db()
        self.assertTrue(n.read)

    def test_home_shows_hierarchy_rollup_for_overseer(self):
        zone2 = Zone.objects.create(conference=self.conference, code="Z2", name="Rollup Zone 2")
        district2 = District.objects.create(zone=zone2, code="D2", name="Rollup District 2")
        Church.objects.create(district=district2, code="C2", name="Rollup Church 2")
        overseer = User.objects.create_user(
            username="overseer",
            password="pass12345",
            role=UserRole.GENERAL_OVERSEER,
            denomination=self.denomination,
        )
        self._login("overseer")
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "District Roll-up")
        self.assertContains(response, "Mission Control")

    def test_executive_kpis_for_overseer(self):
        from sitecontrol.denomination_services import ensure_builtin_denominations
        from sitecontrol.models import Denomination

        ensure_builtin_denominations()
        sda = Denomination.objects.get(code="sda")
        self.conference.denomination = sda
        self.conference.save(update_fields=["denomination"])
        overseer = User.objects.create_user(
            username="go_kpi",
            password="pass12345",
            role=UserRole.GENERAL_OVERSEER,
            denomination=sda,
        )
        factory = RequestFactory()
        request = factory.get("/")
        request.user = overseer
        request.session = {}
        kpis = get_executive_kpis(request, overseer)
        self.assertIsNotNone(kpis)
        self.assertGreaterEqual(kpis["church_count"], 1)

    def test_action_queue_structure(self):
        treasury = User.objects.create_user(
            username="t_queue",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        factory = RequestFactory()
        request = factory.get("/")
        request.user = treasury
        request.session = {"current_church_id": str(self.church.id)}
        queue = get_action_queue(request, treasury)
        self.assertIsInstance(queue, list)

    def test_pct_change_handles_zero_prior(self):
        self.assertIsNone(pct_change(Decimal("0"), Decimal("0")))
        self.assertIsNone(pct_change(Decimal("10"), Decimal("0")))
        self.assertIsNone(pct_change(Decimal("20"), Decimal("10")))
        self.assertIsNone(pct_change(Decimal("2005"), Decimal("130")))
        self.assertAlmostEqual(pct_change(Decimal("300"), Decimal("200")), 50.0)

    def test_control_center_filters_duplicate_queue_items(self):
        raw = [
            {"kind": "transaction_approvals", "title": "Transaction approvals"},
            {"kind": "announcement_approvals", "title": "Announcement approvals"},
            {"kind": "overdue_remittances", "title": "Overdue remittances"},
        ]
        filtered = filter_action_queue_for_control_center(raw)
        kinds = {item["kind"] for item in filtered}
        self.assertEqual(kinds, {"announcement_approvals"})

    def test_home_shows_secretary_meetings_panel(self):
        secretary = User.objects.create_user(
            username="secretary",
            password="pass12345",
            role=UserRole.SECRETARY,
            church=self.church,
        )
        self._login("secretary")
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Upcoming Meetings")

    def test_home_200_for_overseer_and_secretary(self):
        overseer = User.objects.create_user(
            username="ov2",
            password="pass12345",
            role=UserRole.GENERAL_OVERSEER,
            denomination=self.denomination,
        )
        secretary = User.objects.create_user(
            username="sec2", password="pass12345", role=UserRole.SECRETARY, church=self.church
        )
        for username in ("treasury", "ov2", "sec2"):
            self._login(username)
            response = self.client.get(reverse("dashboard:home"))
            self.assertEqual(response.status_code, 200, username)


class HealthCheckTests(TestCase):
    def test_health_includes_database_ok(self):
        response = self.client.get(reverse("health_check"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["checks"]["database"], "ok")


class PurgeNotificationsCommandTests(DashboardTestMixin, TestCase):
    def test_purge_old_notifications(self):
        from django.core.management import call_command

        user = User.objects.create_user(
            username="purge_u", password="pass12345", role=UserRole.MEMBER, church=self.church
        )
        old_read = notify_user(user, "Old", "read")
        old_read.read = True
        old_read.save(update_fields=["read"])
        Notification.objects.filter(pk=old_read.pk).update(
            created_at=timezone.now() - timedelta(days=100)
        )
        fresh = notify_user(user, "Fresh", "keep")
        call_command("purge_old_notifications")
        self.assertFalse(Notification.objects.filter(pk=old_read.pk).exists())
        self.assertTrue(Notification.objects.filter(pk=fresh.pk).exists())


class ThisWeekPulseTests(DashboardTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        super().setUpTestData()
        from members.models import Visitor, VisitorFollowUpStatus

        cls.secretary = User.objects.create_user(
            username="pulse_sec",
            password="pass12345",
            role=UserRole.SECRETARY,
            church=cls.church,
        )
        cls.treasury = User.objects.create_user(
            username="pulse_treas",
            password="pass12345",
            role=UserRole.TREASURY,
            church=cls.church,
        )
        Visitor.objects.create(
            church=cls.church,
            first_name="Ada",
            last_name="Visitor",
            visit_date=timezone.localdate() - timedelta(days=2),
            follow_up_status=VisitorFollowUpStatus.NEW,
        )

    def setUp(self):
        from accounts.mfa import SESSION_MFA_VERIFIED

        self.client = Client()
        self._mfa_key = SESSION_MFA_VERIFIED

    def _login(self, username):
        self.client.login(username=username, password="pass12345")
        session = self.client.session
        session[self._mfa_key] = True
        session["current_church_id"] = str(self.church.id)
        session.save()

    def test_secretary_home_shows_this_week_pulse(self):
        self._login("pulse_sec")
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["show_this_week_pulse"])
        self.assertIsNotNone(response.context["this_week_pulse"])
        self.assertContains(response, "This week")
        self.assertContains(response, "Visitors")
        self.assertGreaterEqual(response.context["this_week_pulse"]["counts"]["visitors"], 1)

    def test_treasury_without_member_focus_hides_pulse(self):
        self._login("pulse_treas")
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        # Treasury layout does not enable the pastoral pulse panel.
        self.assertFalse(response.context.get("show_this_week_pulse"))
        self.assertTrue(response.context.get("show_teller_console"))


class DashboardScopeAndWidgetTests(DashboardTestMixin, TestCase):
    def test_resolve_scope_focuses_active_church_finance(self):
        from dashboard.scope import resolve_dashboard_scope

        user = User.objects.create_user(
            username="scope_u",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        factory = RequestFactory()
        request = factory.get("/")
        request.user = user
        request.session = {"current_church_id": str(self.church.id)}

        scope = resolve_dashboard_scope(request)
        self.assertEqual(scope.level, "CHURCH")
        self.assertEqual(scope.finance_church_ids, (self.church.pk,))

    def test_build_kpi_widgets_orders_pastoral_profile(self):
        from dashboard.scope import DashboardScope
        from dashboard.widgets import build_kpi_widgets

        scope = DashboardScope(
            level="CHURCH",
            church_ids=(self.church.pk,),
            primary_church=self.church,
            label=self.church.name,
            finance_church_ids=(self.church.pk,),
            finance_scope_label=self.church.name,
        )
        user = User.objects.create_user(
            username="pastor_widgets",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=self.church,
        )
        widgets = build_kpi_widgets(
            user=user,
            dashboard_role="leadership",
            scope=scope,
            finance_bundle={
                "member_count": 3,
                "church_count": 9,
                "district_count": 2,
                "action_items": 2,
                "pending_transactions": 1,
                "overdue_remittances": 0,
            },
            pending_transfers=1,
            is_control_center=True,
        )
        ids = [w["id"] for w in widgets]
        self.assertIn("active_members", ids)
        self.assertIn("pending_transfers", ids)
        self.assertNotIn("churches", ids)
        self.assertNotIn("action_items", ids)
        self.assertLess(ids.index("pending_transfers"), ids.index("active_members"))
        by_id = {w["id"]: w for w in widgets}
        self.assertEqual(by_id["active_members"]["url_name"], "members:list")
        self.assertIn("status=Active", by_id["active_members"]["url_query"])

    def test_build_kpi_widgets_executive_includes_clickable_active_members(self):
        from dashboard.scope import DashboardScope
        from dashboard.widgets import build_kpi_widgets

        scope = DashboardScope(
            level="SUBTREE",
            church_ids=(self.church.pk,),
            primary_church=self.church,
            label="District",
            finance_church_ids=(self.church.pk,),
            finance_scope_label="District",
        )
        user = User.objects.create_user(
            username="exec_widgets",
            password="pass12345",
            role=UserRole.SUPER_ADMIN,
            church=self.church,
        )
        widgets = build_kpi_widgets(
            user=user,
            dashboard_role="admin",
            scope=scope,
            finance_bundle={
                "member_count": 2,
                "church_count": 1,
                "district_count": 1,
                "action_items": 0,
                "pending_transactions": 0,
                "overdue_remittances": 0,
            },
            is_control_center=True,
        )
        ids = [w["id"] for w in widgets]
        self.assertEqual(ids.count("active_members"), 1)
        card = next(w for w in widgets if w["id"] == "active_members")
        self.assertEqual(card["url_name"], "members:list")
        self.assertEqual(card["url_query"], "?status=Active")

    def test_build_kpi_widgets_includes_clickable_care_groups(self):
        from dashboard.scope import DashboardScope
        from dashboard.widgets import build_kpi_widgets

        scope = DashboardScope(
            level="CHURCH",
            church_ids=(self.church.pk,),
            primary_church=self.church,
            label=self.church.name,
            finance_church_ids=(self.church.pk,),
            finance_scope_label=self.church.name,
        )
        user = User.objects.create_user(
            username="care_kpi",
            password="pass12345",
            role=UserRole.SECRETARY,
            church=self.church,
        )
        widgets = build_kpi_widgets(
            user=user,
            dashboard_role="secretary",
            scope=scope,
            finance_bundle={"member_count": 2},
            care_group_count=4,
        )
        card = next(w for w in widgets if w["id"] == "care_groups")
        self.assertEqual(card["value"], 4)
        self.assertEqual(card["url_name"], "members:care_group_list")

    def test_home_care_groups_card_opens_list(self):
        from accounts.mfa import SESSION_MFA_VERIFIED
        from members.models import CareGroup, MemberLocation
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        location = MemberLocation.objects.create(church=self.church, name="East Legon")
        CareGroup.objects.create(
            church=self.church, location=location, name="East Legon cell"
        )
        User.objects.create_user(
            username="care_home",
            password="pass12345",
            role=UserRole.SECRETARY,
            church=self.church,
        )
        client = Client()
        client.login(username="care_home", password="pass12345")
        session = client.session
        session["current_church_id"] = str(self.church.id)
        session[SESSION_MFA_VERIFIED] = True
        session.save()
        response = client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        by_id = {w["id"]: w for w in (response.context.get("dashboard_kpi_widgets") or [])}
        self.assertEqual(by_id["care_groups"]["value"], 1)
        self.assertEqual(by_id["care_groups"]["url_name"], "members:care_group_list")
        self.assertContains(response, reverse("members:care_group_list"))

    def test_stale_open_working_day_warns_health(self):
        from dashboard.services import get_compliance_snapshot, get_organization_health

        church = Church.objects.create(
            district=self.district, code="C-STALE", name="Stale Day Church"
        )
        pastor = User.objects.create_user(
            username="stale_wd_pastor",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=church,
        )
        open_working_day(church, timezone.localdate() - timedelta(days=40), pastor)
        factory = RequestFactory()
        request = factory.get("/")
        request.user = pastor
        request.session = {"current_church_id": str(church.id)}
        compliance = get_compliance_snapshot(request, pastor)
        self.assertGreaterEqual(compliance["working_day_issues"], 1)
        health = get_organization_health(
            request, pastor, compliance=compliance, kpis={"pending_transactions": 0}
        )
        self.assertEqual(health["status"], "warning")
        self.assertEqual(health["label"], "Working day behind")

    def test_pastor_home_renders_unified_kpi_strip(self):
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        User.objects.create_user(
            username="pastor_home",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=self.church,
        )
        client = Client()
        client.login(username="pastor_home", password="pass12345")
        session = client.session
        session["current_church_id"] = str(self.church.id)
        from accounts.mfa import SESSION_MFA_VERIFIED

        session[SESSION_MFA_VERIFIED] = True
        session.save()

        response = client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        widgets = response.context.get("dashboard_kpi_widgets") or []
        self.assertTrue(widgets)
        self.assertContains(response, "Active members", count=1)
        self.assertContains(response, reverse("members:list") + "?status=Active")
        self.assertTrue(response.context.get("show_finance_charts"))
        ids = [w["id"] for w in widgets]
        self.assertIn("income_mtd", ids)
        self.assertIn("mtd_tithe", ids)
        self.assertIn("mtd_combined", ids)
        self.assertContains(response, "Tithe MTD")
        by_id = {w["id"]: w for w in widgets}
        self.assertEqual(by_id["income_mtd"]["url_name"], "transactions:transaction_list")
        self.assertEqual(by_id["mtd_combined"]["url_name"], "transactions:transaction_list")
        self.assertIn("type=RECEIPT", by_id["income_mtd"]["url_query"])
        self.assertNotEqual(by_id["income_mtd"]["url_name"], "transactions:record_receipt")

    def test_secretary_home_omits_finance_kpis(self):
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        User.objects.create_user(
            username="sec_home_kpi",
            password="pass12345",
            role=UserRole.SECRETARY,
            church=self.church,
        )
        client = Client()
        client.login(username="sec_home_kpi", password="pass12345")
        session = client.session
        session["current_church_id"] = str(self.church.id)
        from accounts.mfa import SESSION_MFA_VERIFIED

        session[SESSION_MFA_VERIFIED] = True
        session.save()

        response = client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        ids = [w["id"] for w in (response.context.get("dashboard_kpi_widgets") or [])]
        self.assertIn("active_members", ids)
        self.assertNotIn("mtd_tithe", ids)
        self.assertNotIn("income_mtd", ids)
        self.assertFalse(response.context.get("show_teller_console"))
        self.assertContains(response, "Active members", count=1)
        self.assertNotContains(response, "Tithe MTD")
        self.assertIsNotNone(response.context.get("membership_analysis"))
        self.assertContains(response, "Membership")
        self.assertNotContains(response, "memberCompareChart")
        self.assertNotContains(response, "By congregation")
        self.assertNotContains(response, "Counts use membership status Active")

    def test_district_pastor_defaults_to_subtree_exception_board(self):
        from permissions.org_scope import apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        Church.objects.create(district=self.district, code="C2", name="Second Church")
        prior = (timezone.now().date().replace(day=1) - timedelta(days=1)).replace(day=1)
        MonthlyCutoff.objects.create(
            church=self.church,
            month=prior,
            transferred=False,
            total_tithe=Decimal("40.00"),
            total_combined=Decimal("0"),
        )
        user = User.objects.create_user(
            username="dp_home",
            password="pass12345",
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
        )
        apply_org_scope(
            user,
            role=UserRole.DISTRICT_PASTOR,
            church=self.church,
            district=self.district,
        )
        user.save()
        client = Client()
        client.login(username="dp_home", password="pass12345")
        session = client.session
        from accounts.mfa import SESSION_MFA_VERIFIED

        session[SESSION_MFA_VERIFIED] = True
        session.save()

        response = client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["dashboard_scope"].level, "SUBTREE")
        self.assertFalse(response.context.get("church_focused"))
        self.assertFalse(response.context.get("show_teller_console"))
        self.assertIsNone(response.context.get("attendance_panel"))
        ids = [w["id"] for w in (response.context.get("dashboard_kpi_widgets") or [])]
        self.assertIn("mtd_net", ids)
        self.assertIn("expense_mtd", ids)
        self.assertIn("mtd_combined", ids)
        self.assertIn("churches", ids)
        self.assertNotIn("income_mtd", ids)
        self.assertContains(response, "Combined MTD")
        self.assertContains(response, "Net MTD")
        self.assertContains(response, "Churches needing attention")
        self.assertContains(response, "Congregation")
        self.assertIsNone(response.context.get("active_church"))
        self.assertIsNotNone(response.context.get("scope_switcher"))
        board = response.context.get("exception_board") or []
        self.assertTrue(any(row["church"] == "Test Church" for row in board))
        test_row = next(row for row in board if row["church"] == "Test Church")
        self.assertTrue(any("Overdue remittance" in issue for issue in test_row["issues"]))

    def test_district_treasurer_home_shows_tithe_and_subtree(self):
        from permissions.org_scope import apply_org_scope
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        Church.objects.create(district=self.district, code="C2T", name="Second Treas Church")
        user = User.objects.create_user(
            username="dt_home",
            password="pass12345",
            role=UserRole.DISTRICT_TREASURY,
            church=self.church,
        )
        apply_org_scope(
            user,
            role=UserRole.DISTRICT_TREASURY,
            church=self.church,
            district=self.district,
        )
        user.save()
        client = Client()
        client.login(username="dt_home", password="pass12345")
        session = client.session
        from accounts.mfa import SESSION_MFA_VERIFIED

        session[SESSION_MFA_VERIFIED] = True
        session.save()

        response = client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["dashboard_scope"].level, "SUBTREE")
        self.assertEqual(response.context["dashboard_role"], "district_treasury")
        ids = [w["id"] for w in (response.context.get("dashboard_kpi_widgets") or [])]
        self.assertIn("mtd_tithe", ids)
        self.assertIn("mtd_combined", ids)
        self.assertIn("expense_mtd", ids)
        self.assertTrue(response.context.get("show_finance_chart"))
        self.assertEqual(response.context.get("finance_chart_series"), "tithe")
        self.assertContains(response, 'data-finance-chart="combined"')
        self.assertContains(response, 'data-finance-chart="expense"')
        self.assertContains(response, 'data-finance-chart="compare"')
        self.assertContains(response, "finance-chart-data")
        self.assertContains(response, "cc-finance-chart__plot")
        combined = client.get(reverse("dashboard:home") + "?finance_chart=combined")
        self.assertEqual(combined.context.get("finance_chart_series"), "combined")
        compare = client.get(reverse("dashboard:home") + "?finance_chart=compare")
        self.assertEqual(compare.context.get("finance_chart_series"), "compare")
        self.assertIn("expense", compare.context["finance_chart_payload"])

    def test_home_kpis_follow_open_working_month_not_clock(self):
        from datetime import date

        from accounts.mfa import SESSION_MFA_VERIFIED
        from permissions.services import ensure_permission_matrix
        from remittance.models import RemittancePolicy
        from remittance.services import ensure_default_policies_for_church

        ensure_permission_matrix()
        posting = date(2026, 1, 15)
        ensure_default_policies_for_church(self.church)
        RemittancePolicy.objects.filter(unit_type="CHURCH", unit_id=self.church.pk).update(
            effective_from=date(2025, 1, 1)
        )
        pastor = User.objects.create_user(
            username="wd_pastor",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=self.church,
        )
        User.objects.create_user(
            username="wd_treasury",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        open_working_day(self.church, posting, pastor)
        txn = record_receipt(
            church=self.church,
            created_by=User.objects.get(username="wd_treasury"),
            tithe_amount=Decimal("80.00"),
            combined_amount=Decimal("20.00"),
            income_amount=Decimal("10.00"),
        )
        approve_transaction(txn, pastor)
        self.assertEqual(txn.date, posting)
        self.assertNotEqual(timezone.localdate().month, 1)

        client = Client()
        client.login(username="wd_treasury", password="pass12345")
        session = client.session
        session["current_church_id"] = str(self.church.id)
        session[SESSION_MFA_VERIFIED] = True
        session.save()

        response = client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        by_id = {w["id"]: w for w in (response.context.get("dashboard_kpi_widgets") or [])}
        self.assertIn("mtd_tithe", by_id)
        self.assertIn("mtd_net", by_id)
        self.assertIn("expense_mtd", by_id)
        self.assertIn("mtd_combined", by_id)
        self.assertEqual(by_id["mtd_net"]["report_key"], "financial_summary")
        self.assertEqual(by_id["expense_mtd"]["report_key"], "financial_summary")
        self.assertIn("period=monthly", by_id["mtd_net"]["url_query"])
        self.assertContains(response, "/reports/financial_summary/?period=monthly")
        self.assertEqual(by_id["mtd_tithe"]["value"], Decimal("80.00"))
        self.assertEqual(by_id["mtd_combined"]["value"], Decimal("20.00"))
        self.assertEqual(by_id["mtd_tithe"]["url_name"], "transactions:transaction_list")
        self.assertEqual(by_id["mtd_combined"]["url_name"], "transactions:transaction_list")
        self.assertEqual(by_id["income_mtd"]["url_name"], "transactions:transaction_list")
        self.assertIn("type=RECEIPT", by_id["mtd_tithe"]["url_query"])
        self.assertIn("date_from=2026-01-01", by_id["mtd_tithe"]["url_query"])
        self.assertIn("date_to=2026-01-31", by_id["mtd_tithe"]["url_query"])
        self.assertEqual(response.context.get("finance_as_of"), posting)
        self.assertIn("January", by_id["mtd_tithe"]["hint"])
        self.assertTrue(response.context.get("chart_has_activity"))
        self.assertIn("Jan 2026", response.context["trend_labels"])

    def test_subtree_kpis_use_per_church_business_month(self):
        from datetime import date

        from accounts.mfa import SESSION_MFA_VERIFIED
        from dashboard.metrics import build_executive_finance_bundle
        from permissions.services import ensure_permission_matrix

        ensure_permission_matrix()
        from datetime import date as date_type

        from remittance.models import RemittancePolicy
        from remittance.services import ensure_default_policies_for_church

        church_b = Church.objects.create(
            district=self.district, code="C2", name="August Church"
        )
        ensure_default_policies_for_church(church_b)
        ensure_default_policies_for_church(self.church)
        RemittancePolicy.objects.filter(unit_type="CHURCH", unit_id=church_b.pk).update(
            effective_from=date_type(2025, 1, 1)
        )
        RemittancePolicy.objects.filter(unit_type="CHURCH", unit_id=self.church.pk).update(
            effective_from=date_type(2025, 1, 1)
        )
        aug = date(2026, 8, 10)
        pastor_b = User.objects.create_user(
            username="aug_pastor",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=church_b,
        )
        pastor_a = User.objects.create_user(
            username="dec_pastor",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=self.church,
        )
        treasury_b = User.objects.create_user(
            username="aug_treas",
            password="pass12345",
            role=UserRole.TREASURY,
            church=church_b,
        )
        treasury = User.objects.create_user(
            username="dist_treasury",
            password="pass12345",
            role=UserRole.DISTRICT_TREASURY,
            church=self.church,
        )
        from permissions.org_scope import apply_org_scope

        apply_org_scope(
            treasury,
            role=UserRole.DISTRICT_TREASURY,
            church=self.church,
            district=self.district,
        )
        treasury.save()
        open_working_day(church_b, aug, pastor_b)
        aug_txn = record_receipt(
            church=church_b,
            created_by=treasury_b,
            tithe_amount=Decimal("55.00"),
            combined_amount=Decimal("0"),
            income_amount=Decimal("0"),
        )
        approve_transaction(aug_txn, pastor_b)

        dec = timezone.localdate().replace(day=15)
        open_working_day(self.church, dec, pastor_a)
        treas_a = User.objects.create_user(
            username="dec_treas",
            password="pass12345",
            role=UserRole.TREASURY,
            church=self.church,
        )
        dec_txn = record_receipt(
            church=self.church,
            created_by=treas_a,
            tithe_amount=Decimal("99.00"),
            combined_amount=Decimal("0"),
            income_amount=Decimal("0"),
        )
        approve_transaction(dec_txn, pastor_a)

        from permissions.scoping import get_manageable_churches

        manageable = get_manageable_churches(treasury)
        church_ids = list(manageable.values_list("id", flat=True))
        scope_churches = list(manageable.filter(pk__in=church_ids))
        bundle = build_executive_finance_bundle(
            church_ids=church_ids,
            finance_church_ids=church_ids,
            finance_scope_label="scope",
            manageable=manageable,
            month_start_date=None,
            period_label="Mixed business months",
            compliance={"overdue_count": 0, "locked_periods": 0},
            finance_scope="scope",
            scope_churches=scope_churches,
        )
        self.assertEqual(bundle["mtd_tithe"], Decimal("154.00"))
        self.assertEqual(bundle["period_label"], "Mixed business months")
