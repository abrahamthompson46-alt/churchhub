#!/usr/bin/env bash
# Post-deploy smoke checks for ChurchHub on a VPS (systemd + Nginx).
# Usage: BASE_URL=https://your.host ./scripts/vps_smoke.sh
# Optional: HEALTH_TOKEN=secret (when CHURCHHUB_HEALTH_TOKEN is set in production;
# otherwise the script tries to read CHURCHHUB_HEALTH_TOKEN from repo .env)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
BASE_URL="${BASE_URL%/}"
HEALTH_TOKEN="${HEALTH_TOKEN:-}"

if [[ -z "$HEALTH_TOKEN" && -f "${ROOT}/.env" ]]; then
  _ht="$(grep -E '^CHURCHHUB_HEALTH_TOKEN=' "${ROOT}/.env" 2>/dev/null | tail -n1 | cut -d= -f2- | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//" || true)"
  if [[ -n "$_ht" ]]; then
    HEALTH_TOKEN="$_ht"
    echo "Health probes: using CHURCHHUB_HEALTH_TOKEN from .env"
  fi
fi

fail=0
check() {
  local path="$1"
  local expect="${2:-200}"
  local code
  local curl_args=(-s -o /dev/null -w "%{http_code}")
  if [[ -n "$HEALTH_TOKEN" ]]; then
    curl_args+=(-H "X-Health-Token: ${HEALTH_TOKEN}")
  fi
  code="$(curl "${curl_args[@]}" "${BASE_URL}${path}")"
  if [[ "$code" == "$expect" ]]; then
    echo "OK  ${path} -> ${code}"
  else
    echo "FAIL ${path} -> ${code} (expected ${expect})"
    if [[ "$code" == "401" && "$path" == *health* ]]; then
      echo "      Hint: set CHURCHHUB_HEALTH_TOKEN in .env or run HEALTH_TOKEN=... BASE_URL=... $0"
    fi
    fail=1
  fi
}

echo "ChurchHub smoke: ${BASE_URL}"
check "/health/live/" 200
check "/health/ready/" 200
check "/accounts/login/" 200
check "/portal/login/" 200
# Unauthenticated staff home should redirect to login.
check "/dashboard/" 302

if [[ "$fail" -eq 0 ]]; then
  echo "Smoke passed."
else
  echo "Smoke failed."
  exit 1
fi