"""MCP tools against a live knowledge graph.

    RCNUM_SPARQL_ENDPOINT=http://localhost:3030/rcnum/sparql pytest -m integration
    RCNUM_MCP_URL=http://localhost:8000/mcp RCNUM_MCP_API_KEY=... pytest -m integration   # through the container

Skipped automatically when no endpoint is reachable (e.g. in CI).
"""

import json
import os
import urllib.request

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from rcnum_graphrag.mcp_server import server

ENDPOINT = os.environ.get("RCNUM_SPARQL_ENDPOINT", "http://localhost:3030/rcnum/sparql")
MCP_URL = os.environ.get("RCNUM_MCP_URL")


def _reachable(url: str) -> bool:
    try:
        urllib.request.urlopen(url, timeout=2)
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False
    return True


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not _reachable(MCP_URL.rsplit("/", 1)[0] + "/health" if MCP_URL else ENDPOINT + "?query=ASK%7B%7D"),
        reason="no knowledge-graph / MCP endpoint reachable",
    ),
]


def client() -> Client:
    if MCP_URL:
        headers = (
            {"Authorization": f"Bearer {os.environ['RCNUM_MCP_API_KEY']}"} if "RCNUM_MCP_API_KEY" in os.environ else {}
        )
        return Client(streamable_http_client(MCP_URL, http_client=httpx2.AsyncClient(headers=headers, timeout=60)))
    server.configure(ENDPOINT)
    return Client(server.mcp)


async def call(name: str, args: dict) -> dict | str:
    async with client() as c:
        result = await c.call_tool(name, args)
    text = result.content[0].text
    if result.is_error:
        raise AssertionError(text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


async def test_tools_are_listed_read_only():
    async with client() as c:
        tools = (await c.list_tools()).tools
    names = {t.name for t in tools}
    assert {"search_entities", "search_registers", "get_sessions", "get_objet", "find_mentions",
            "describe_entity", "sparql_query", "get_graph_schema"} <= names  # fmt: skip
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


async def test_entity_linking_handles_spelling_variants():
    result = await call("search_entities", {"name": "Guy Gindron", "limit": 3})
    assert result["matches"][0]["iri"] == "pers:3187"
    place = await call("search_entities", {"name": "Corracterie", "kinds": ["place"], "limit": 1})
    assert place["matches"][0]["label"] == "Corraterie"


async def test_keyword_search_with_dates():
    result = await call("search_registers", {"keywords": ["peste"], "date_from": "1546-02-01",
                                             "date_to": "1546-02-28"})  # fmt: skip
    assert any(r["objet"] == "doc:O-41-6-11" and r["heading"] == "Semeur de peste" for r in result["results"])


async def test_sessions_and_objet_with_mentions():
    sessions = await call("get_sessions", {"date_from": "1545-06-25"})
    assert sessions["sessions"][0]["date"] == "1545-06-25" and sessions["sessions"][0]["items"]
    objet = await call("get_objet", {"objet": "doc:O-39-001-01"})
    assert objet["folio"] == "39_f85v°" and set(objet["text"]) == {"1", "3b"}
    assert any(m["ref"] == "topo:T476" for m in objet["mentions"])


async def test_find_mentions_resolves_person_to_surname():
    result = await call("find_mentions", {"entity": "pers:3187", "limit": 5})
    assert result["resolved_to_surnames"] == ["pat:1087"]
    assert result["total_items"] > 0 and "GYNDRON" in result["search_forms"]


async def test_sparql_query_and_rejections():
    rows = await call("sparql_query", {"query": "SELECT (COUNT(?o) AS ?n) WHERE { ?o a rc:Objet }"})
    assert rows["rows"] == [{"n": "13640"}]
    async with client() as c:
        denied = await c.call_tool("sparql_query", {"query": "DROP ALL"})
    assert denied.is_error and "Only read queries" in denied.content[0].text


async def test_person_graph():
    found = await call("find_persons_in_text", {"text": "Que sait-on de Thivent Furjod ?"})
    assert [p["iri"] for p in found["persons"]] == ["pers:2952"]
    graph = await call("get_person_graph", {"entities": ["pers:2952"], "prefer_objets": ["doc:O-40-009-02"]})
    labels = {n["id"]: n["label"] for n in graph["nodes"]}
    rels = {(labels[e["source"]], e["type"], labels[e["target"]]) for e in graph["edges"]}
    assert ("Thivent FURJOD", "SA_FEMME", "Bizansone FALQUET") in rels
    assert ("Pernette FURJOD", "SOEUR_DE", "Thivent FURJOD") in rels
    assert ("RC 40, f. 25v°", "MENTIONNE", "Thivent FURJOD") in rels  # the preferred objet is shown
    assert all(e["source"] in labels and e["target"] in labels for e in graph["edges"])
    # mentions point at the person or at a surname, never at another individual
    kinds = {n["id"]: n["kind"] for n in graph["nodes"]}
    assert all(
        e["target"] == "pers:2952" or kinds[e["target"]] == "surname"
        for e in graph["edges"]
        if e["type"] == "MENTIONNE"
    )
