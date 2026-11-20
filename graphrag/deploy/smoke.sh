#!/usr/bin/env bash
# Smoke test of a running stack through its public entry point.
#   deploy/smoke.sh http://127.0.0.1:18080           CI: fake API key, expects the in-band key error
#   deploy/smoke.sh https://rcnum.example.org --real after a deploy: one real question (~$0.001)
set -euo pipefail
base="${1:?usage: smoke.sh <base url> [--real]}"
real="${2:-}"
fail() { echo "SMOKE FAIL: $*" >&2; exit 1; }

page=$(curl -fsS -D /tmp/smoke-headers "$base/") || fail "GET / failed"
grep -q 'id="root"' <<<"$page" || fail "GET / is not the app"
grep -qi '^content-security-policy:' /tmp/smoke-headers || fail "no Content-Security-Policy header"
grep -qi '^x-content-type-options: nosniff' /tmp/smoke-headers || fail "no X-Content-Type-Options header"
echo "ok   app served with security headers"

[ "$(curl -fsS "$base/api/health")" = '{"status":"ok"}' ] || fail "/api/health"
echo "ok   /api/health"

for path in /metrics /api/metrics; do  # the single-page fallback may answer 200 with the app's HTML
  if curl -s "$base$path" | grep -q 'rcnum_agent_'; then fail "$path exposes the Prometheus metrics"; fi
done
echo "ok   metrics not exposed"

question='{"question":"Combien de séances le Conseil tient-il en janvier 1545 ?"}'
stream=$(curl -fsS -N --max-time 120 -H 'Content-Type: application/json' -d "$question" "$base/api/ask") \
  || fail "POST /api/ask failed"
head -1 <<<"$stream" | grep -q '"type": "start"' || fail "the stream does not start with a start event"
if [ "$real" = "--real" ]; then
  grep -q '"type": "final"' <<<"$stream" || fail "no final answer: $(tail -1 <<<"$stream")"
  echo "ok   real question answered"
else
  grep -q 'clé API' <<<"$stream" || fail "expected the in-band API key error, got: $(tail -1 <<<"$stream")"
  echo "ok   streamed through nginx -> agent -> MCP (in-band key error, as expected)"
fi
echo "SMOKE PASSED"
