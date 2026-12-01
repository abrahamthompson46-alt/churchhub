# VPS release wave (Current)

Short operator path for **`~/apps/churchhub`** systemd deploys, aligned with `docs/DEPLOYMENT_CHECKLIST.md` section C.

## Deploy

```bash
cd ~/apps/churchhub
git pull origin main
source venv/bin/activate   # if used
python manage.py migrate --noinput
python manage.py collectstatic --noinput
# After ledger/ministry category releases (per church that uses teller categories):
python manage.py seed_ledger --church CHURCH_CODE
sudo systemctl restart churchhub
```

Hard-refresh browsers after UI releases (`style.css`, `platform.css`, `app.js` query strings change).

**Data hygiene (optional, after member phone / occupation releases):**

```bash
python manage.py normalize_member_phones --dry-run
python manage.py normalize_member_phones
```

**Quarterly ops:** `python manage.py restore_drill` and verify `manage.py check_production_ready` passes the restore-drill check.

## Automated smoke (optional)

```bash
BASE_URL=https://your-production-host ./scripts/vps_smoke.sh
```

When `CHURCHHUB_HEALTH_TOKEN` is set (production), the script reads it from `~/apps/churchhub/.env` automatically, or pass `HEALTH_TOKEN=...` explicitly. **`401` on `/health/*` without a token means probes are locked down — not a broken app** if login pages return 200.

## Manual smoke (5 min)

| Check | Pass |
|-------|------|
| Staff login `/accounts/login/` | |
| Dashboard loads | |
| Bell → Notifications inbox | |
| Home dropdown → Notifications | |
| Platform `/platform/` (owner) | |
| One finance list page (Transactions) | |
| Campaign list or Report center | |
| Django `/admin/` (break-glass only) | |

## UI roll-out wave 2 (engineering)

**Done in repo:** Design System v5 (`style.css`), platform + Django admin CSS, UCC/permissions `page-shell`, notification wiring.

**In progress (templates):** `page-shell` + `compact-form` on organization, payroll, remittance, and member form pages; prefer `{% include "includes/form_open.html" %}` … `form_close` for new forms.

**Wave 3 (templates):** `page-shell` on announcements, meetings, budgets, assets, ledger lists; compact ledger forms; record receipt/expense cards; `form_actions` on key create/edit flows. Smoke: Announcements list, Record Receipt, Ledger categories.

**Wave 4:** campaigns, approvals, intelligence, giving lists; member + org `form_actions`; campaign compact form. Smoke: Campaign list, Approvals inbox, Add Member.

**Wave 5:** reports welfare/export/run shells, payroll compensation compact form, portal profile/submissions `page-shell`; smoke script adds unauthenticated `/dashboard/` redirect check (`HEALTH_TOKEN` optional for token-gated probes).

**Wave 6:** portal narrow layout classes, member edit Timeline via `form_actions.secondary_url`, `style.css?v=20261130ui6`, checklist ↔ smoke cross-link.

**Wave 7–8:** print slips, staff reset, institution branding, intelligence policy, receipt confirmation toolbar (`ui8`).

**Next:** push full UI stack to VPS; run smoke + manual table; optional polish sign-off.

## Security wave (ops — not code)

From `docs/DEPLOYMENT_CHECKLIST.md` post-bootstrap:

- `DJANGO_DEBUG=False`, strong `SECRET_KEY`, `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS`
- HTTPS at reverse proxy; `SECURE_SSL_REDIRECT` in production
- Redis for cache/rate limits (multi-worker login lockout)
- MFA for privileged roles; platform IP allowlist if required
- Postgres backups + tested restore
- Media: no open sensitive paths (see `DEVELOPMENT/DEPLOYMENT_NOTES.md`)