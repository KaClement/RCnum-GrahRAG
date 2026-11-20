#!/usr/bin/env bash
# Pull the private knowledge-graph image from GHCR and start it on :3030 (CI only).
#   start-kg.sh <github actor> <token>    reads KG_RELEASE; sets the step output ready=true|false
set -euo pipefail
out="${GITHUB_OUTPUT:-/dev/stdout}"
if [ -z "${KG_RELEASE:-}" ]; then
  echo "::notice::Repository variable KG_RELEASE is not set: knowledge-graph jobs skipped (see docs/MAINTAINER.md)."
  echo "ready=false" >> "$out"; exit 0
fi
owner=$(tr '[:upper:]' '[:lower:]' <<<"${GITHUB_REPOSITORY_OWNER:?}")
image="ghcr.io/$owner/rcnum-kg:$KG_RELEASE"
echo "$2" | docker login ghcr.io -u "$1" --password-stdin >/dev/null
if ! docker pull -q "$image"; then
  echo "::warning::Cannot pull $image: push it (make kg-push) and give this repository access to the package."
  echo "ready=false" >> "$out"; exit 0
fi
docker run -d --name kg -p 127.0.0.1:3030:3030 "$image" >/dev/null
for _ in $(seq 60); do
  if curl -fsS "http://127.0.0.1:3030/rcnum/sparql?query=ASK%7B%7D" >/dev/null 2>&1; then
    echo "knowledge graph $KG_RELEASE ready"; echo "ready=true" >> "$out"; exit 0
  fi
  sleep 3
done
docker logs --tail 50 kg; echo "knowledge graph did not become ready" >&2; exit 1
