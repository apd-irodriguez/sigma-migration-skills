#!/usr/bin/env bash
# Mint a ThoughtSpot REST v2 bearer token for a repeatable service identity via
# Trusted Authentication — no interactive SSO, no stored password.
#
# Prereqs (admin, one-time): Develop → Customizations → Security Settings →
# enable Trusted Authentication → copy the secret_key.
#
# Usage:  eval "$(TS_HOST=https://x.thoughtspot.cloud TS_USERNAME=svc@you.com \
#                 TS_SECRET_KEY=*** scripts/get-ts-token.sh)"
# Sets TS_TOKEN in the calling shell (24h validity).
set -euo pipefail
: "${TS_HOST:?set TS_HOST (https://<org>.thoughtspot.cloud)}"
: "${TS_USERNAME:?set TS_USERNAME (the service/user to mint a token for)}"
: "${TS_SECRET_KEY:?set TS_SECRET_KEY (Trusted-Auth secret from Security Settings)}"

case "$TS_HOST" in
  https://*) ;;
  *) echo "TS_HOST must use https://" >&2; exit 1 ;;
esac

CURL_TLS=()
if [ -n "${TS_INSECURE_TLS:-}" ]; then
  echo "WARNING: TS_INSECURE_TLS set — TLS certificate verification is DISABLED. Do not use in production." >&2
  CURL_TLS=(-k)
fi

PAYLOAD=$(python3 -c 'import json,os; print(json.dumps({
  "username": os.environ["TS_USERNAME"],
  "secret_key": os.environ["TS_SECRET_KEY"],
  "validity_time_in_sec": 86400
}))')

RESP=$(printf '%s' "$PAYLOAD" | curl -sf "${CURL_TLS[@]}" -X POST \
  "${TS_HOST%/}/api/rest/2.0/auth/token/full" \
  -H "Content-Type: application/json" \
  --data-binary @-) || {
    echo "token request failed — check TS_HOST / TS_USERNAME / TS_SECRET_KEY and that Trusted Auth is enabled" >&2
    exit 1; }

TOKEN=$(printf '%s' "$RESP" | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])" 2>/dev/null) || true
if [ -z "${TOKEN:-}" ] || [ "$TOKEN" = "null" ]; then
  echo "no token in response" >&2; exit 1
fi
printf 'export TS_TOKEN=%q\n' "$TOKEN"
