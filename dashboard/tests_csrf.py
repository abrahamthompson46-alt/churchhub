"""CSRF enforcement on session-mutating dashboard actions."""

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from organization.models import Church, Conference, District, Zone
from permissions.roles import UserRole
from permissions.services import ensure_permission_matrix
from sitecontrol.models import Denomination

User = get_user_model()


class SwitchChurchCsrfTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_permission_matrix()
        denom = Denomination.objects.create(code="csrf_sw", name="CSRF Switch", is_active=True)
        conf = Conference.objects.create(code="CSRSW", name="CSRF Conf", denomination=denom)
        zone = Zone.objects.create(conference=conf, code="CSRSZ", name="CSRF Zone")
        dist = District.objects.create(zone=zone, code="CSRSD", name="CSRF Dist")
        cls.church = Church.objects.create(district=dist, code="CSRCH", name="CSRF Church")
        cls.user = User.objects.create_user(
            username="csrf_switcher",
            password="pass12345",
            role=UserRole.LOCAL_PASTOR,
            church=cls.church,
        )

    def test_switch_church_requires_csrf_token(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        url = reverse("dashboard:switch_church")
        response = csrf_client.post(url, {"church": str(self.church.pk)})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("current_church_id", csrf_client.session)