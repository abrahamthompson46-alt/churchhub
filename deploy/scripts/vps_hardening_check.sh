#!/usr/bin/env bash
# ChurchHub VPS hardening verification (read-only; safe on production)
#
# Usage on the server (as churchhub or root):
#   cd /home/churchhub/apps/churchhub   # or your __WEBROOT__
#   source venv/bin/activate
#   export DJANGO_SETTINGS_MODULE=church_system.settings.production
#   bash deploy/scripts/vps_hardening_check.sh
#
# Checks: Django production env, Redis/cache, Nginx private media routing (no disk bypass).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
PUBLIC_URL="${CHURCHHUB_PUBLIC_URL:-}"

echo "=== ChurchHub VPS hardening check ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="
echo "App root: $ROOT"
echo "Host: $(hostname -f 2>/dev/null || hostname)"
echo

fail=0
warn=0

note_ok() { echo "OK: $1"; }
note_fail() { echo "FAIL: $1"; fail=$((fail + 1)); }
note_warn() { echo "WARN: $1"; warn=$((warn + 1)); }

if [[ -x "$ROOT/venv/bin/python" ]]; then
  PY="$ROOT/venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY=python3
else
  note_fail "Python not found"
  exit 1
fi

if [[ -f "$ROOT/manage.py" ]]; then
  echo "--- Django check_production_ready (strict) ---"
  if "$PY" manage.py check_production_ready --strict 2>&1; then
    note_ok "check_production_ready"
  else
    note_fail "check_production_ready — fix MISSING rows in .env / settings"
  fi
else
  note_fail "manage.py missing under $ROOT"
fi

echo
echo "--- Nginx: private /media/ must proxy to Django (not disk alias) ---"
NGINX_DUMP=""
if command -v nginx >/dev/null 2>&1; then
  if sudo nginx -t >/dev/null 2>&1; then
    NGINX_DUMP="$(sudo nginx -T 2>/dev/null || true)"
  else
    note_warn "nginx -t failed — fix vhost before relying on this check"
  fi
else
  note_warn "nginx binary not found — skip vhost scan"
fi

if [[ -n "$NGINX_DUMP" ]]; then
  PUBLIC_HOST=""
  if [[ -n "$PUBLIC_URL" ]]; then
    PUBLIC_HOST="${PUBLIC_URL#https://}"
    PUBLIC_HOST="${PUBLIC_HOST#http://}"
    PUBLIC_HOST="${PUBLIC_HOST%%/*}"
  fi

  NGINX_MEDIA_SOURCE=""
  for vhost in /etc/nginx/sites-enabled/churchhub /etc/nginx/sites-available/churchhub; do
    if [[ -n "$PUBLIC_HOST" && -r "$vhost" ]] && grep -q "$PUBLIC_HOST" "$vhost"; then
      NGINX_MEDIA_SOURCE="$(cat "$vhost")"
      break
    fi
  done
  if [[ -z "$NGINX_MEDIA_SOURCE" && -n "$PUBLIC_HOST" ]]; then
    NGINX_MEDIA_SOURCE="$(echo "$NGINX_DUMP" | awk -v host="$PUBLIC_HOST" '
      $0 ~ ("server_name[[:space:]].*" host) { in_srv=1 }
      in_srv && /^[[:space:]]*server[[:space:]]*\{/ && !($0 ~ ("server_name[[:space:]].*" host)) { exit }
      in_srv { print }
    ')"
  fi
  if [[ -z "$NGINX_MEDIA_SOURCE" ]]; then
    NGINX_MEDIA_SOURCE="$NGINX_DUMP"
  fi

  # Catch-all location /media/ { ... } — not /media/platform/... (branding may use alias).
  MEDIA_BLOCK="$(echo "$NGINX_MEDIA_SOURCE" | awk '
    /^[[:space:]]*location \/media\/ \{/ { capture=1; block=$0; next }
    capture { block=block "\n" $0 }
    capture && /^[[:space:]]*\}/ { print block; capture=0; block="" }
  ')"

  if [[ -z "$MEDIA_BLOCK" ]]; then
    note_warn "No exact 'location /media/' block in nginx -T (custom vhost?)"
  elif echo "$MEDIA_BLOCK" | grep -qE 'proxy_pass[[:space:]]+(http|https|unix:)'; then
    note_ok "location /media/ proxies to application"
  elif echo "$MEDIA_BLOCK" | grep -qE 'proxy_pass[[:space:]]+[A-Za-z0-9_-]+'; then
    note_ok "location /media/ proxies to application (upstream)"
  elif echo "$MEDIA_BLOCK" | grep -q 'alias'; then
    note_fail "location /media/ uses alias — bypasses Django protected_media (see deploy/nginx/churchhub.conf)"
  else
    note_warn "location /media/ block found but proxy_pass not detected — review manually"
  fi

  if echo "$NGINX_MEDIA_SOURCE" | grep -q 'location /internal-media/'; then
    note_ok "internal-media location present for X-Accel-Redirect"
  else
    note_warn "No /internal-media/ block — MEDIA_X_ACCEL_REDIRECT may not work"
  fi
fi

echo
echo "--- Optional: anonymous fetch of a non-public media path ---"
PROBE_PATH="${CHURCHHUB_MEDIA_PROBE_PATH:-/media/members/photos/probe-not-a-real-file.jpg}"
if [[ -n "$PUBLIC_URL" ]] && command -v curl >/dev/null 2>&1; then
  code="$(curl -sS -o /dev/null -w "%{http_code}" "${PUBLIC_URL%/}${PROBE_PATH}" || true)"
  case "$code" in
    302|401|403|404)
      note_ok "Anonymous probe returned $code (not an open file leak)"
      ;;
    200)
      note_fail "Anonymous probe returned 200 — media may be served without auth"
      ;;
    *)
      note_warn "Anonymous probe returned HTTP $code — review manually"
      ;;
  esac
else
  note_warn "Set CHURCHHUB_PUBLIC_URL to run anonymous media probe via curl"
fi

echo
echo "--- Backup restore drill (operator) ---"
BACKUP_DIR="${CHURCHHUB_BACKUP_DIR:-$ROOT/backups}"
DRILL_DIR="$BACKUP_DIR/restore_drills"
if [[ -d "$DRILL_DIR" ]]; then
  latest="$(find "$DRILL_DIR" -maxdepth 1 -name 'drill_*.json' -type f -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)"
  if [[ -z "$latest" ]]; then
    note_warn "No restore_drill JSON under $DRILL_DIR — run: manage.py restore_drill"
  else
    note_ok "Restore drill log present ($(basename "$latest"))"
  fi
else
  note_warn "Restore drill dir missing ($DRILL_DIR) — quarterly restore_drill recommended"
fi

echo
echo "--- Infra (optional) ---"
if [[ -f "$ROOT/deploy/scripts/wave1_infra_verify.sh" ]]; then
  bash "$ROOT/deploy/scripts/wave1_infra_verify.sh" || note_warn "wave1_infra_verify reported issues"
fi

echo
echo "=== Summary: fail=$fail warn=$warn ==="
if [[ "$fail" -gt 0 ]]; then
  exit 1
fi
exit 0