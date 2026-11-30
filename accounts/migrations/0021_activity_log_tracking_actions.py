from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0020_session_epoch_password_history"),
    ]

    operations = [
        migrations.AlterField(
            model_name="useractivitylog",
            name="action",
            field=models.CharField(
                choices=[
                    ("LOGIN", "Login"),
                    ("LOGOUT", "Logout"),
                    ("PASSWORD_CHANGE", "Password Change"),
                    ("ROLE_CHANGE", "Role Change"),
                    ("CHURCH_ASSIGN", "Church Assignment"),
                    ("USER_CREATE", "User Created"),
                    ("USER_DEACTIVATE", "User Deactivated"),
                    ("USER_ACTIVATE", "User Activated"),
                    ("INVITE_SENT", "Invitation Sent"),
                    ("INVITE_ACCEPTED", "Invitation Accepted"),
                    ("INVITE_REVOKED", "Invitation Revoked"),
                    ("INVITE_RESENT", "Invitation Resent"),
                    ("PROFILE_UPDATE", "Profile Updated"),
                    ("EMAIL_CHANGE", "Email Changed"),
                    ("SCOPE_CHANGE", "Organization Scope Changed"),
                    ("MFA_ENROLL", "MFA Enrolled"),
                    ("MFA_VERIFY", "MFA Verified"),
                    ("MFA_RECOVERY", "MFA Recovery Code Used"),
                    ("MFA_EMAIL", "MFA Email Code Used"),
                    ("MFA_TRUSTED_DEVICE", "MFA Trusted Device Login"),
                    ("INSTITUTION_BRANDING_UPDATE", "Institution Branding Updated"),
                    ("SYSTEM_SETTINGS_UPDATE", "System Settings Updated"),
                    ("SESSION_REVOKE", "Other Sessions Revoked"),
                    ("LOGIN_FAILED", "Login Failed"),
                    ("PORTAL_LOGIN", "Portal Login"),
                    ("USER_ACTION", "User Action"),
                ],
                max_length=30,
            ),
        ),
    ]