#!/usr/bin/env bash
# One-shot: create churchhub_drill DB, set CHURCHHUB_BACKUP_DRILL_DATABASE_URL, run restore_drill.
# Run on the VPS from the app root (after migrate), as the deploy user:
#   cd ~/apps/churchhub && source venv/bin/activate
#   export DJANGO_SETTINGS_MODULE=church_system.settings.production
#   bash deploy/scripts/vps_setup_restore_drill.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

if [[ ! -x "$ROOT/venv/bin/python" ]]; then
  echo "Missing venv at $ROOT/venv"
  exit 1
fi

PY="$ROOT/venv/bin/python"
export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-church_system.settings.production}"

if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi

read -r DB_USER DB_NAME DB_HOST DB_PORT DRILL_URL BACKUP_FILE OPERATOR <<<"$(
  "$PY" <<'PY'
import os
import sys
from pathlib import Path
from urllib.parse import quote_plus

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "church_system.settings.production")
import django

django.setup()
from django.conf import settings

db = settings.DATABASES["default"]
user = (db.get("USER") or "").strip()
name = (db.get("NAME") or "").strip()
host = (db.get("HOST") or "127.0.0.1").strip() or "127.0.0.1"
port = str(db.get("PORT") or "5432")
password = db.get("PASSWORD") or ""

if not user or not name:
    print("ERROR missing USER/NAME in DATABASES", file=sys.stderr)
    sys.exit(1)

drill_db = "churchhub_drill"
drill_url = (
    f"postgres://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{drill_db}"
)

backup_dir = Path(os.environ.get("CHURCHHUB_BACKUP_DIR", "backups"))
candidates = sorted(
    backup_dir.glob("churchhub_*.sql.gz"),
    key=lambda p: p.stat().st_mtime,
    reverse=True,
)
if not candidates:
    print("ERROR no churchhub_*.sql.gz under", backup_dir, file=sys.stderr)
    sys.exit(1)

operator = os.environ.get("USER", "ops")
# stdout: fields for bash read (no spaces in paths)
print(user, name, host, port, drill_url, str(candidates[0]), operator)
PY
)"

echo "Live DB user=${DB_USER} name=${DB_NAME} host=${DB_HOST}:${DB_PORT}"
echo "Drill DB: churchhub_drill"
echo "Backup: ${BACKUP_FILE}"

if ! sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='${DB_USER}'" | grep -q 1; then
  echo "ERROR: PostgreSQL role '${DB_USER}' not found (app DB user from Django)."
  echo "Roles on this host:"
  sudo -u postgres psql -c '\du'
  exit 1
fi

if ! sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='churchhub_drill'" | grep -q 1; then
  sudo -u postgres psql -c "CREATE DATABASE churchhub_drill OWNER \"${DB_USER}\";"
  echo "Created database churchhub_drill."
else
  echo "Database churchhub_drill already exists."
fi

ENV_FILE="$ROOT/.env"
MARKER="CHURCHHUB_BACKUP_DRILL_DATABASE_URL"
if [[ -f "$ENV_FILE" ]] && grep -q "^${MARKER}=" "$ENV_FILE" 2>/dev/null; then
  echo "${MARKER} already in .env"
else
  ENV_FILE="$ENV_FILE" MARKER="$MARKER" DRILL_URL="$DRILL_URL" "$PY" -c '
import os
path = os.environ["ENV_FILE"]
marker = os.environ["MARKER"]
url = os.environ["DRILL_URL"]
with open(path, "a", encoding="utf-8") as f:
    raw = b""
    try:
        raw = open(path, "rb").read()
    except OSError:
        pass
    if raw and not raw.endswith(b"\n"):
        f.write("\n")
    f.write("# Throwaway DB for restore_drill (not production)\n")
    f.write(f"{marker}={url}\n")
print("Appended", marker, "to", path)
'
fi

export CHURCHHUB_BACKUP_DRILL_DATABASE_URL="$DRILL_URL"

echo "--- dry-run ---"
"$PY" manage.py restore_drill \
  --input "$BACKUP_FILE" \
  --operator "$OPERATOR" \
  --dry-run

echo "--- restore drill ---"
"$PY" manage.py restore_drill \
  --input "$BACKUP_FILE" \
  --operator "$OPERATOR"

echo "--- done ---"
ls -lt "$ROOT/backups/restore_drills/" 2>/dev/null | head -3 || true