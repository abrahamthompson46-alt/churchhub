"""Statement presentation and export helpers."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from organization.models import Church, Conference, District, Zone
from permissions.org_scope import OrgScopeLevel, apply_org_scope
from permissions.roles import UserRole
from reports.exporters import export_statement_pdf, statement_pdf_bytes
from reports.presentation import build_report_document_context, normalize_kpi_tone
from reports.services import build_report
from sitecontrol.models import Denomination

User = get_user_model()


class ReportPresentationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        conf = Conference.objects.create(name="Pres Conf", code="PRC")
        zone = Zone.objects.create(name="Pres Z", code="PRZ", conference=conf)
        district = District.objects.create(name="Pres D", code="PRD", zone=zone)
        cls.church = Church.objects.create(name="Pres Church", code="PRCH", district=district)
        cls.treasury = User.objects.create_user(
            username="pres_treasury",
            password="pass12345",
            role=UserRole.TREASURY,
            church=cls.church,
        )

    def test_normalize_kpi_tone_maps_ok(self):
        self.assertEqual(normalize_kpi_tone("ok"), "success")

    def test_multi_church_letterhead_uses_access_scope(self):
        denom = Denomination.objects.create(name="Letter Denom", code="LDN", is_active=True)
        conf = Conference.objects.create(name="Letter Conf", code="LCF", denomination=denom)
        zone = Zone.objects.create(name="Letter Zone", code="LZN", conference=conf)
        district = District.objects.create(name="Letter Dist", code="LDT", zone=zone)
        church_a = Church.objects.create(
            name="Letter Church A",
            code="LCA",
            district=district,
            financials_provisioned=True,
        )
        Church.objects.create(
            name="Letter Church B",
            code="LCB",
            district=district,
            financials_provisioned=True,
        )
        admin = User.objects.create_user(
            username="letter_ca",
            password="pass12345",
            role=UserRole.CONFERENCE_ADMIN,
            denomination=denom,
        )
        apply_org_scope(
            admin,
            role=UserRole.CONFERENCE_ADMIN,
            scope_level=OrgScopeLevel.CONFERENCE,
            conference=conf,
            denomination=denom,
            church=church_a,
        )
        admin.save()
        request = RequestFactory().get("/")
        request.user = admin
        document = build_report_document_context(request)
        self.assertEqual(document["scope_label"], "All churches in your access scope")
        self.assertEqual(document["church_count"], 2)
        self.assertTrue(document["multi_church"])

    def test_income_statement_has_footer_totals(self):
        request = RequestFactory().get("/")
        request.user = self.treasury
        data = build_report("income_statement", request, period="monthly")
        footer = data["statement"].get("footer_totals") or []
        labels = [row["label"] for row in footer]
        self.assertIn("Net surplus / (deficit)", labels)

    def test_statement_pdf_response(self):
        request = RequestFactory().get("/")
        request.user = self.treasury
        data = build_report("financial_summary", request, period="monthly")
        response = export_statement_pdf(data, filename="summary.pdf")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_balance_sheet_pdf_includes_matching_column_totals(self):
        request = RequestFactory().get("/")
        request.user = self.treasury
        data = build_report("balance_sheet", request, period="monthly")
        content, content_type = statement_pdf_bytes(data)
        self.assertEqual(content_type, "application/pdf")
        self.assertTrue(content.startswith(b"%PDF"))
        self.assertEqual(
            data["statement"]["columns"]["left_total"]["amount"],
            data["statement"]["columns"]["right_total"]["amount"],
        )