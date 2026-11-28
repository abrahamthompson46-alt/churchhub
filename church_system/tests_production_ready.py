"""Tests for check_production_ready management command."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings


class CheckProductionReadyTests(TestCase):
    @override_settings(
        DEBUG=False,
        DJANGO_ENV="production",
        MEDIA_X_ACCEL_REDIRECT=True,
        REQUIRE_REDIS=True,
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.redis.RedisCache",
                "LOCATION": "redis://127.0.0.1:6379/1",
            }
        },
        MFA_ENCRYPTION_KEY="test-key-32-chars-minimum!!!!",
        HEALTH_CHECK_TOKEN="test-health-token",
        REDIS_URL="redis://127.0.0.1:6379/1",
        CHURCHHUB_PUBLIC_URL="https://mychurch.example.com",
        SESSION_ABSOLUTE_AGE=43200,
        SECURE_HSTS_SECONDS=31536000,
    )
    def test_strict_reports_ok_for_hardened_fixture(self):
        out = StringIO()
        call_command("check_production_ready", stdout=out)
        text = out.getvalue()
        self.assertIn("OK: MEDIA_X_ACCEL_REDIRECT enabled", text)
        self.assertIn("OK: Cache uses Redis when REQUIRE_REDIS", text)