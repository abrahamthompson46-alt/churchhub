# ChurchHub VPS runbook (Current)

Quick operational steps for a typical Ubuntu VPS deployment at `~/apps/churchhub`.

## Deploy application update

```bash
cd ~/apps/churchhub
source venv/bin/activate
git pull origin main
python manage.py migrate
python manage.py collectstatic --noinput
sudo systemctl restart churchhub
```

## Permission matrix (when `permissions/registry.py` changed)

```bash
python manage.py seed_permissions --reset
```

District Treasurers and similar role defaults update only after re-seed. Prefer a maintenance window; overrides may reset with `--reset`.

## Smoke checks after deploy

1. Login + MFA (privileged user).
2. Dashboard loads (action queue, remittance alerts).
3. `Remittance desk` and `Settlement Desk` (Incoming tab).
4. One pending approval path if you have test data.

## Rollback

```bash
git log -3 --oneline
git checkout <previous-sha>
python manage.py migrate   # only if migrations were not destructive
sudo systemctl restart churchhub
```

Prefer forward-fix on production unless the migration is irreversible.

## Logs

```bash
sudo journalctl -u churchhub -n 100 --no-pager
```

---

**Recommended:** backup PostgreSQL and media before migrations that touch finance or remittance tables.