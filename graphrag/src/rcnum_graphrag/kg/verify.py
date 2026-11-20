"""Smoke-test a running SPARQL endpoint against a release manifest."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

GRAPH_COUNTS = "SELECT ?g (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } } GROUP BY ?g"
RELEASE_ID = """
SELECT ?id WHERE { GRAPH <%s> { ?r <http://purl.org/dc/terms/identifier> ?id ;
                                   <http://www.w3.org/ns/prov#generatedAtTime> ?t } }"""
UNION_PROBE = """
PREFIX rc: <http://purl.org/rcnum/onto/rc#>
SELECT (COUNT(DISTINCT ?o) AS ?n) WHERE { ?s rc:objet ?o . ?o a rc:Objet }"""


def _post(endpoint: str, query: str, timeout: float) -> dict:
    data = urllib.parse.urlencode({"query": query}).encode()
    req = urllib.request.Request(endpoint, data=data, headers={"Accept": "application/sparql-results+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def sparql(endpoint: str, query: str, timeout: float = 60) -> list[dict]:
    """Run a SELECT query and return its bindings."""
    return _post(endpoint, query, timeout)["results"]["bindings"]


def wait_for(endpoint: str, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            _post(endpoint, "ASK {}", timeout=5)
            return
        except Exception:
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


def verify(endpoint: str, release_dir: Path, wait: float = 0) -> list[str]:
    """Return a list of problems (empty list = endpoint serves this release)."""
    release = json.loads((release_dir / "release.json").read_text(encoding="utf-8"))
    if wait:
        wait_for(endpoint, wait)

    problems = []
    live = {b["g"]["value"]: int(b["n"]["value"]) for b in sparql(endpoint, GRAPH_COUNTS)}
    for graph, expected in release["graphs"].items():
        actual = live.get(graph)
        if actual != expected:
            problems.append(f"{graph}: expected {expected} triples, endpoint has {actual}")
    unexpected = set(live) - set(release["graphs"]) - {release["meta_graph"]}
    problems += [f"unexpected graph on endpoint: {g}" for g in sorted(unexpected)]

    ids = [b["id"]["value"] for b in sparql(endpoint, RELEASE_ID % release["meta_graph"])]
    if ids != [release["release_id"]]:
        problems.append(f"endpoint serves release {ids}, expected {release['release_id']}")

    objets = int(sparql(endpoint, UNION_PROBE)[0]["n"]["value"])
    if objets == 0:
        problems.append("union default graph returns no rc:Objet (is unionDefaultGraph enabled?)")
    return problems
