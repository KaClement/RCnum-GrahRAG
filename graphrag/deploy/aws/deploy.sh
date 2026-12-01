#!/bin/bash
# Roll out one RCnum release on the shared EC2 host: settings from SSM, images from ECR, docker compose,
# then its site on the host's shared Caddy.
#   sudo bash /opt/rcnum/deploy.sh <image-tag>     run by the deploy workflow (SSM) and by the host's boot script
#   sudo bash /opt/rcnum/deploy.sh --rollback      back to the release before the current one
# If the new release does not become healthy, it switches back to the previous one and exits non-zero.
# Touches nothing of the other app on the host, except its own site file in /opt/edge/sites.
set -euo pipefail
cd /opt/rcnum
APP=rcnum
REGION=${AWS_REGION:-eu-central-1}
export AWS_DEFAULT_REGION=$REGION
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGISTRY="$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com"

if [ "${1:-}" = "--rollback" ]; then
  TAG=$(cat .previous_tag 2>/dev/null) || { echo "no previous release recorded" >&2; exit 1; }
else
  TAG=${1:?usage: deploy.sh <image-tag> | --rollback}
fi

# Settings and secrets -> .env, readable by root only. /rcnum/kg_release -> KG_RELEASE=...
umask 077
{
  aws ssm get-parameters-by-path --path "/$APP" --with-decryption \
      --query 'Parameters[].[Name,Value]' --output text |
    while IFS=$'\t' read -r name value; do
      printf '%s=%s\n' "$(basename "$name" | tr '[:lower:]' '[:upper:]')" "$value"
    done
  printf 'REGISTRY=%s\nIMAGE_TAG=%s\nAWS_REGION=%s\n' "$REGISTRY" "$TAG" "$REGION"
} > .env.new
mv .env.new .env
umask 022
grep -q '^KG_RELEASE=set-me$' .env && { echo "set /$APP/kg_release first (make kg-push-aws)" >&2; exit 1; }
SITE=$(sed -n 's/^SITE_ADDRESS=//p' .env)

compose() { docker compose -f compose.yml --env-file .env "$@"; }
edge() { docker compose -p edge -f /opt/edge/compose.yml "$@"; }
reload_caddy() {
  for _ in $(seq 1 15); do
    edge exec -T caddy caddy reload --config /etc/caddy/Caddyfile 2>/dev/null && return 0
    sleep 2
  done
  return 1
}
health() {   # end to end: shared Caddy (HTTPS, certificate included) -> nginx -> agent
  curl -fsS --retry 30 --retry-delay 3 --retry-all-errors --resolve "$SITE:443:127.0.0.1" \
    "https://$SITE/api/health" >/dev/null
}

# The shared Caddy is installed by AR6 Explorer's deploy; this app only adds its site to it.
[ -f /opt/edge/compose.yml ] || { echo "no shared Caddy in /opt/edge: deploy AR6 Explorer first" >&2; exit 1; }
docker network create edge >/dev/null 2>&1 || true
mkdir -p /data/$APP/cache
chown 10002:10002 /data/$APP/cache   # the agent's user (agent/Dockerfile)

aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null
compose pull --quiet

PREVIOUS=$(cat .current_tag 2>/dev/null || true)
up() { compose up -d --wait --wait-timeout 300 --remove-orphans; }
site() {
  sed "s|__SITE_ADDRESS__|$SITE|" "$APP.caddy" > "/opt/edge/sites/$APP.caddy.new"
  chmod 644 "/opt/edge/sites/$APP.caddy.new"
  mv "/opt/edge/sites/$APP.caddy.new" "/opt/edge/sites/$APP.caddy"
  reload_caddy
}
if ! up || ! site || ! health; then
  echo "release $TAG is not healthy" >&2
  compose logs --tail 40 agent mcp kg >&2 || true
  if [ -n "$PREVIOUS" ] && [ "$PREVIOUS" != "$TAG" ]; then
    sed -i "s/^IMAGE_TAG=.*/IMAGE_TAG=$PREVIOUS/" .env
    up || true
    echo "rolled back to $PREVIOUS" >&2
  else
    # Nothing to go back to: take the site out so the shared Caddy never keeps a broken site
    rm -f "/opt/edge/sites/$APP.caddy" && reload_caddy || true
  fi
  exit 1
fi

if [ "$TAG" != "$PREVIOUS" ]; then
  [ -n "$PREVIOUS" ] && echo "$PREVIOUS" > .previous_tag
  echo "$TAG" > .current_tag
fi
docker image prune -f >/dev/null      # dangling layers only: the other app's images are never touched
echo "deployed $TAG (knowledge graph $(sed -n 's/^KG_RELEASE=//p' .env))"
