#!/usr/bin/env bash
# Self-hosted server only, run by hand (production on AWS uses deploy/aws/deploy.sh, see docs/AWS.md).
#   deploy/deploy.sh v1.2.0      check out the tag, pull its images from the registry, restart, wait healthy
#   deploy/deploy.sh --rollback  redeploy the previously deployed tag (the current one failed its smoke test)
#   deploy/deploy.sh --current   redeploy the current tag (a deployment failed halfway)
# Needs IMAGE_REGISTRY (e.g. ghcr.io/<owner>/) in .env and `docker login ghcr.io` done once.
set -euo pipefail
cd "$(dirname "$0")/.."
P=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)
STATE=.deploy-state   # line 1: current tag, line 2: previous tag (not versioned)

current=$(sed -n 1p "$STATE" 2>/dev/null || true)
previous=$(sed -n 2p "$STATE" 2>/dev/null || true)
if [ "${1:-}" = "--rollback" ]; then
  tag="${previous:?no previous deployment recorded in $STATE}"
  echo "rolling back from ${current:-?} to $tag"
elif [ "${1:-}" = "--current" ]; then
  tag="${current:?no deployment recorded in $STATE}"
  echo "redeploying $tag"
else
  tag="${1:?usage: deploy.sh <tag> | --rollback}"
fi
grep -q '^IMAGE_REGISTRY=.\+' .env || { echo "IMAGE_REGISTRY is not set in .env" >&2; exit 1; }

git fetch --tags --quiet
git checkout --quiet "$tag"                     # compose files, Caddyfile, alert rules of that version
export MCP_VERSION="$tag" AGENT_VERSION="$tag" WEB_VERSION="$tag"
"${P[@]}" pull --quiet mcp agent web
"${P[@]}" up -d --no-build --wait --wait-timeout 300

if [ "${1:-}" = "--rollback" ]; then
  printf '%s\n%s\n' "$tag" "$current" > "$STATE"
elif [ "${1:-}" != "--current" ]; then
  [ "$tag" = "$current" ] || printf '%s\n%s\n' "$tag" "$current" > "$STATE"
fi
echo "deployed $tag"
