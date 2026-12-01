from django.test import SimpleTestCase

from church_system.phone import normalize_phone_storage


class NormalizePhoneStorageTests(SimpleTestCase):
    def test_strips_parentheses_spaces_and_slashes(self):
        self.assertEqual(normalize_phone_storage("(053) 790/1885"), "0537901885")

    def test_empty(self):
        self.assertEqual(normalize_phone_storage(""), "")
        self.assertEqual(normalize_phone_storage(None), "")