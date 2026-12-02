from django.core.management import call_command
from django.test import TestCase

from accounts.models import UserRole
from organization.models import Church
class SeedBoardDemoPersonasTests(TestCase):
    def setUp(self):
        call_command("setup_churchhub", no_input=True, skip_demo_data=True, verbosity=0)

    def test_seed_board_demo_personas_idempotent(self):
        church = Church.objects.get(code="TC01")
        call_command("seed_board_demo_personas", church_code=church.code, verbosity=0)
        call_command("seed_board_demo_personas", church_code=church.code, verbosity=0)

        from django.contrib.auth import get_user_model

        User = get_user_model()
        district = User.objects.get(username="board.district")
        self.assertEqual(district.role, UserRole.DISTRICT_TREASURY)
        self.assertEqual(district.scope_district_id, church.district_id)
        self.assertTrue(User.objects.filter(username="board.treasurer").exists())
        self.assertTrue(User.objects.filter(username="board.checker").exists())

