"""MFA enrollment and login challenge enforcement."""

from django.shortcuts import redirect

from accounts.mfa import (
    SESSION_MFA_PENDING_USER,
    request_has_trusted_device,
    session_mfa_verified,
    user_requires_mfa,
    mark_mfa_verified,
)
from church_system.flash import flash_warning
from accounts.services import get_client_ip, log_activity

MFA_EXEMPT_PREFIXES = (
    "/accounts/login",
    "/accounts/logout",
    "/accounts/password",
    "/accounts/invite/accept",
    "/accounts/mfa/",
    "/portal/login",
    "/portal/confirm",
    "/portal/password",
    "/admin/login",
    "/static/",
    # Public branding only — private /media/* requires MFA-verified sessions.
    "/media/platform/branding/",
    "/media/denominations/branding/",
    "/health/",
    "/metrics/",
)

# Session key set while a platform operator is impersonating an institution user.
IMPERSONATION_ACTIVE_SESSION_KEY = "impersonation_active"


class MfaEnforcementMiddleware:
    """
    Block privileged sessions until MFA is enrolled and verified.

    - Privileged user without enrollment → enroll only.
    - Privileged user with enrollment but session not verified → verify only
      (covers edge cases after password login before challenge completes).
    - Pending MFA user id in session (password OK, not logged in) → verify only.
    - Valid trusted-device cookie → mark session verified and continue.
    - Active platform impersonation → skip MFA enroll/verify so operators cannot
      bind TOTP to the impersonated account (session is audited separately).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        if any(path.startswith(prefix) for prefix in MFA_EXEMPT_PREFIXES):
            return self.get_response(request)

        # Support impersonation must not trigger MFA enrollment on the target user.
        if request.session.get(IMPERSONATION_ACTIVE_SESSION_KEY) or request.session.get(
            "platform_impersonator_id"
        ):
            return self.get_response(request)

        pending_id = request.session.get(SESSION_MFA_PENDING_USER)
        if pending_id and not request.user.is_authenticated:
            return redirect("accounts:mfa_verify")

        user = request.user
        if not user.is_authenticated:
            return self.get_response(request)

        if not user_requires_mfa(user):
            return self.get_response(request)

        if not user.mfa_enabled:
            if not path.startswith("/accounts/mfa/"):
                flash_warning(
                    request,
                    "Multi-factor authentication is required for your role. Please enroll now.",
                )
                return redirect("accounts:mfa_enroll")
            return self.get_response(request)

        if not session_mfa_verified(request):
            if request_has_trusted_device(request, user):
                mark_mfa_verified(request)
                log_activity(
                    user,
                    "MFA_TRUSTED_DEVICE",
                    ip_address=get_client_ip(request),
                )
                return self.get_response(request)
            if not path.startswith("/accounts/mfa/"):
                flash_warning(request, "Enter your authenticator code to continue.")
                return redirect("accounts:mfa_verify")
            return self.get_response(request)

        return self.get_response(request)


class SessionLifecycleMiddleware:
    """Absolute session age and logout-all via User.session_epoch."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.contrib.auth import logout
        from django.utils import timezone

        from accounts.session_security import (
            SESSION_EPOCH_KEY,
            SESSION_STARTED_AT,
            session_epoch_mismatch,
            session_exceeded_absolute_age,
            stamp_session,
        )

        user = getattr(request, "user", None)
        if not user or not user.is_authenticated or not hasattr(request, "session"):
            return self.get_response(request)

        if request.session.get(SESSION_EPOCH_KEY) is None:
            stamp_session(request, user)
        elif session_epoch_mismatch(request, user):
            logout(request)
            flash_warning(
                request,
                "This session ended because you signed out everywhere or changed your password.",
            )
            return redirect("login")

        if not request.session.get(SESSION_STARTED_AT):
            request.session[SESSION_STARTED_AT] = timezone.now().isoformat()
            request.session.modified = True
        elif session_exceeded_absolute_age(request):
            logout(request)
            flash_warning(request, "Your session expired. Please sign in again.")
            return redirect("login")

        return self.get_response(request)


_ACTIVITY_SKIP_PREFIXES = (
    "/static/",
    "/media/",
    "/health/",
    "/metrics/",
    "/accounts/login",
    "/accounts/logout",
    "/portal/login",
    "/portal/logout",
)

_ACTIVITY_SKIP_NAMES = frozenset({
    "login",
    "logout",
    "password_change",
    "mfa_verify",
    "mfa_enroll",
})


class UserActivityMiddleware:
    """Log successful mutating staff requests for institution activity review."""

    MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.method not in self.MUTATING or response.status_code >= 400:
            return response
        path = request.path
        if any(path.startswith(prefix) for prefix in _ACTIVITY_SKIP_PREFIXES):
            return response
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return response
        if getattr(user, "is_platform_user", False):
            return response

        match = getattr(request, "resolver_match", None)
        url_name = (match.url_name or "") if match else ""
        if url_name in _ACTIVITY_SKIP_NAMES:
            return response

        view_name = (match.view_name or "") if match else ""
        log_activity(
            user,
            "USER_ACTION",
            ip_address=get_client_ip(request),
            details={
                "method": request.method,
                "path": path[:256],
                "url_name": url_name,
                "view": view_name[:128],
                "status": response.status_code,
            },
        )
        return response
