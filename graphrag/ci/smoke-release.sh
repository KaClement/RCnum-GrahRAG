#!/usr/bin/env sh
# A tiny synthetic knowledge-graph release (a handful of invented triples, no corpus data) so the
# whole stack can start in CI without the private data: build/releases/smoke/.
set -eu
dir=build/releases/smoke
mkdir -p "$dir"
cat <<'NQ' | gzip -n > "$dir/kg.nq.gz"
<http://purl.org/rcnum/doc/S-0-1> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://purl.org/rcnum/onto/rc#Seance> <http://purl.org/rcnum/graph/registre/smoke> .
<http://purl.org/rcnum/doc/S-0-1> <http://purl.org/rcnum/onto/rc#date> "1545-01-01"^^<http://www.w3.org/2001/XMLSchema#date> <http://purl.org/rcnum/graph/registre/smoke> .
<http://purl.org/rcnum/doc/S-0-1> <http://purl.org/rcnum/onto/rc#objet> <http://purl.org/rcnum/doc/O-0-1-1> <http://purl.org/rcnum/graph/registre/smoke> .
<http://purl.org/rcnum/doc/O-0-1-1> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://purl.org/rcnum/onto/rc#Objet> <http://purl.org/rcnum/graph/registre/smoke> .
<http://purl.org/rcnum/graph/registre/smoke> <http://purl.org/dc/terms/identifier> "smoke" <http://purl.org/rcnum/graph/meta> .
NQ
printf '{"release_id": "smoke", "status": "passed", "union_default_graph": true, "graphs": {}}\n' > "$dir/release.json"
echo "$dir written"
