"""Print production-readiness gaps without exposing secret values."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from church_system.backup_ops import resolve_backup_dir


class Command(BaseCommand):
    help = (
        "Check env/settings needed for a controlled production deploy. "
        "Does not print secret values. Host TLS, UFW, Fail2Ban, and restore "
        "drills remain operator steps."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit 1 when any recommended production item is missing.",
        )

    def handle(self, *args, **options):
        rows = []

        def note(ok, label, detail=""):
            rows.append((ok, label, detail))

        debug = bool(getattr(settings, "DEBUG", True))
        note(not debug, "DEBUG is False", f"DEBUG={debug}")
        note(bool((getattr(settings, "MFA_ENCRYPTION_KEY", "") or "").strip()), "MFA_ENCRYPTION_KEY set")
        note(bool((getattr(settings, "HEALTH_CHECK_TOKEN", "") or "").strip()), "CHURCHHUB_HEALTH_TOKEN set")
        note(bool((getattr(settings, "REDIS_URL", "") or "").strip()), "REDIS_URL set")
        public = (getattr(settings, "CHURCHHUB_PUBLIC_URL", "") or "").strip()
        note(public.startswith("https://"), "CHURCHHUB_PUBLIC_URL is https", public or "(empty)")
        beat = getattr(settings, "CELERY_BEAT_SCHEDULE", {}) or {}
        note("remind-birthday-desk-daily" in beat, "Celery Beat includes birthday reminder")
        note("purge-birthday-flyers-weekly" in beat, "Celery Beat includes flyer purge")
        note("remind-visitor-follow-up-daily" in beat, "Celery Beat includes visitor follow-up")
        note("database-backup-daily" in beat, "Celery Beat includes database backup")
        note(int(getattr(settings, "SESSION_ABSOLUTE_AGE", 0) or 0) > 0, "Absolute session age configured")
        note(int(getattr(settings, "SECURE_HSTS_SECONDS", 0) or 0) >= 31536000, "HSTS at least 1 year")

        env_name = (getattr(settings, "DJANGO_ENV", "") or "").strip().lower()
        note(env_name == "production", "DJANGO_ENV is production", env_name or "(empty)")

        if not debug:
            note(
                bool(getattr(settings, "MEDIA_X_ACCEL_REDIRECT", False)),
                "MEDIA_X_ACCEL_REDIRECT enabled (private media via Nginx internal)",
            )

        if env_name == "production" and not debug:
            drill_ok, drill_detail = self._restore_drill_recent()
            note(drill_ok, "Restore drill logged within 90 days", drill_detail)

        cache_backend = (settings.CACHES.get("default") or {}).get("BACKEND", "")
        require_redis = bool(getattr(settings, "REQUIRE_REDIS", False))
        redis_ok = "redis" in cache_backend.lower()
        note(
            redis_ok or not require_redis,
            "Cache uses Redis when REQUIRE_REDIS",
            cache_backend.rsplit(".", 1)[-1] if cache_backend else "(none)",
        )

        missing = 0
        for ok, label, detail in rows:
            mark = "OK" if ok else "MISSING"
            if not ok:
                missing += 1
            extra = f" ({detail})" if detail else ""
            self.stdout.write(f"{mark}: {label}{extra}")

        self.stdout.write("")
        self.stdout.write(
            "Operator-only (this command cannot do them): TLS at the edge, "
            "UFW/Fail2Ban, offsite backup, Nginx vhost alignment, "
            "bash deploy/scripts/vps_hardening_check.sh, manage.py migrate, "
            "manage.py reencrypt_mfa_secrets, manage.py restore_drill."
        )
        if options["strict"] and missing:
            raise CommandError(f"{missing} production check(s) failed.")

    def _restore_drill_recent(self, max_age_days: int = 90) -> tuple[bool, str]:
        log_dir: Path = resolve_backup_dir(None) / "restore_drills"
        if not log_dir.is_dir():
            return False, f"no {log_dir}"
        logs = sorted(log_dir.glob("drill_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not logs:
            return False, "no drill_*.json logs (run manage.py restore_drill)"
        newest = logs[0]
        age = datetime.now(timezone.utc) - datetime.fromtimestamp(
            newest.stat().st_mtime, tz=timezone.utc
        )
        if age > timedelta(days=max_age_days):
            return (
                False,
                f"latest {newest.name} is {age.days} days old (re-run quarterly)",
            )
        return True, newest.name
