"""
Idempotent demo users for maker–checker remittance flows (board / pilot demos).

Usage:
    python manage.py seed_board_demo_personas
    python manage.py seed_board_demo_personas --church-code DEMO
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.models import UserRole
from accounts.services import sync_role_groups
from organization.models import Church
from permissions.org_scope import OrgScopeLevel

User = get_user_model()

BOARD_DEMO_USERS = (
    {
        "username": "board.treasurer",
        "password": "BoardDemo2026!",
        "role": UserRole.TREASURY,
        "first_name": "Ada",
        "last_name": "Treasurer",
        "email": "board.treasurer@demo.churchhub",
        "church_bound": True,
        "scope": None,
    },
    {
        "username": "board.checker",
        "password": "BoardDemo2026!",
        "role": UserRole.LOCAL_PASTOR,
        "first_name": "Ben",
        "last_name": "Checker",
        "email": "board.checker@demo.churchhub",
        "church_bound": True,
        "scope": None,
    },
    {
        "username": "board.district",
        "password": "BoardDemo2026!",
        "role": UserRole.DISTRICT_TREASURY,
        "first_name": "Diana",
        "last_name": "District",
        "email": "board.district@demo.churchhub",
        "church_bound": True,
        "scope": OrgScopeLevel.DISTRICT,
    },
)


class Command(BaseCommand):
    help = "Create board-demo users: church treasurer (maker), checker, district receiver."

    def add_arguments(self, parser):
        parser.add_argument(
            "--church-code",
            default="",
            help="Church code (default: first church in DB).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print actions without writing.",
        )

    def handle(self, *args, **options):
        church = self._resolve_church(options["church_code"])
        district = church.district
        if not district:
            raise CommandError(f"Church {church.code} has no district.")

        created = 0
        for spec in BOARD_DEMO_USERS:
            if options["dry_run"]:
                self.stdout.write(f"Would ensure user {spec['username']} ({spec['role']})")
                continue
            user, was_created = self._ensure_user(spec, church, district)
            if was_created:
                created += 1
            self.stdout.write(f"  {spec['username']} ({spec['role']}) — {'created' if was_created else 'exists'}")

        if options["dry_run"]:
            return

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Board demo personas ready"))
        self.stdout.write(f"  Church:   {church.name} ({church.code})")
        self.stdout.write(f"  District: {district.name}")
        self.stdout.write("")
        self.stdout.write("  Month-close story (use three browsers or incognito):")
        self.stdout.write("    1. board.treasurer — Record remittance on Remittance desk")
        self.stdout.write("    2. board.checker   — Approve journal on Pending approvals")
        self.stdout.write("    3. board.district  — Confirm received on Settlement desk (inbound row)")
        self.stdout.write("")
        self.stdout.write(self.style.WARNING(f"  Shared password: {BOARD_DEMO_USERS[0]['password']}"))
        self.stdout.write(f"  ({created} user(s) created this run)")

    def _resolve_church(self, code: str) -> Church:
        if code:
            try:
                return Church.objects.select_related("district__zone__conference").get(
                    code__iexact=code.strip()
                )
            except Church.DoesNotExist as exc:
                raise CommandError(f"No church with code {code!r}.") from exc
        demo = (
            Church.objects.select_related("district")
            .filter(name__icontains="DEMO")
            .order_by("code")
            .first()
        )
        if demo:
            return demo
        church = Church.objects.select_related("district").order_by("code").first()
        if not church:
            raise CommandError("No churches in database.")
        return church

    def _ensure_user(self, spec, church, district):
        user, created = User.objects.get_or_create(
            username=spec["username"],
            defaults={
                "email": spec["email"],
                "role": spec["role"],
                "church": church if spec["church_bound"] else None,
                "first_name": spec["first_name"],
                "last_name": spec["last_name"],
                "is_staff": False,
                "is_superuser": False,
                "is_platform_user": False,
            },
        )
        if created:
            user.set_password(spec["password"])
        user.role = spec["role"]
        user.church = church if spec["church_bound"] else None
        if spec["scope"] == OrgScopeLevel.DISTRICT:
            user.scope_level = OrgScopeLevel.DISTRICT
            user.scope_district = district
        user.is_active = True
        user.save()
        sync_role_groups(user)
        return user, created