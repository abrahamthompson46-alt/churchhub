#!/usr/bin/env bash
# Post-deploy smoke checks for ChurchHub on a VPS (systemd + Nginx).
# Usage: BASE_URL=https://your.host ./scripts/vps_smoke.sh
# Optional: HEALTH_TOKEN=secret (when CHURCHHUB_HEALTH_TOKEN is set in production)

set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
BASE_URL="${BASE_URL%/}"
HEALTH_TOKEN="${HEALTH_TOKEN:-}"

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