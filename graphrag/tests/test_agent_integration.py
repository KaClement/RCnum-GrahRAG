"""Agent against the live knowledge graph (real MCP tools, scripted model).

Also checks that the few-shot examples in the system prompt still match the data:
if a release changes an identifier or a folio, these tests fail before the prompt
starts teaching the model wrong facts.
"""

import pytest
from test_agent import FakeLLM, text, tool_use, turn
from test_mcp_integration import ENDPOINT, _reachable

from rcnum_graphrag.agent.config import Settings
from rcnum_graphrag.agent.loop import run_agent
from rcnum_graphrag.agent.prompts import SYSTEM_PROMPT
from rcnum_graphrag.agent.tools import open_toolbox

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _reachable(ENDPOINT + "?query=ASK%7B%7D"), reason="no knowledge-graph endpoint reachable"),
]
SETTINGS = Settings(mcp_url=None, sparql_endpoint=ENDPOINT, max_steps=5)


@pytest.fixture(autouse=True)
def fresh_server():
    """Each test has its own event loop; the in-process server's HTTP client must not outlive it."""
    from rcnum_graphrag.mcp_server import server

    server.configure(ENDPOINT)


async def call(name, args):
    async with open_toolbox(SETTINGS) as box:
        outcome = await box.call(name, args)
    assert outcome.ok, outcome.text
    return outcome.data


async def test_agent_runs_real_tools_and_collects_sources():
    llm = FakeLLM(
        turn(
            tool_use(
                "a", "search_registers", {"keywords": ["peste"], "date_from": "1546-02-01", "date_to": "1546-02-28"}
            )
        ),
        turn(tool_use("b", "get_objet", {"objet": "doc:O-41-6-11"})),
        turn(text("Bon guet ordonné (RC 41, f. 13, 12 février 1546).")),
    )
    async with open_toolbox(SETTINGS) as box:
        assert [d["name"] for d in box.definitions] == sorted(d["name"] for d in box.definitions)
        events = [e async for e in run_agent(llm, box, "Q ?", SETTINGS)]
    final = events[-1]
    assert (
        final["type"] == "final" and final["sources"][0]["cite_as"] == "RC 41, f. 13" and final["sources"][0]["cited"]
    )
    sent = llm.calls[1]["messages"][-1]["content"][0]["content"]
    assert "doc:O-41-6-11" in sent  # the real search result went back to the model


async def test_few_shot_example_1_still_matches_the_data():
    found = await call("search_registers", {"keywords": ["peste"], "date_from": "1546-02-01", "date_to": "1546-02-28"})
    assert any(r["objet"] == "doc:O-41-6-11" and r["heading"] == "Semeur de peste" for r in found["results"])
    objet = await call("get_objet", {"objet": "doc:O-41-6-11"})
    assert objet["cite_as"] == "RC 41, f. 13" and objet["date"] == "1546-02-12"
    assert "bon guet sus tel engresseurs" in objet["text"]["unspecified"]


async def test_few_shot_example_2_still_matches_the_data():
    match = (await call("search_entities", {"name": "Guy Gindron", "limit": 1}))["matches"][0]
    assert match["iri"] == "pers:3187" and match["label"] == "GINDRON, Guy"
    mentions = await call("find_mentions", {"entity": "pers:3187", "limit": 50})
    assert all("Guy Gindron, de Lausanne" in (i["heading"] or "") for i in mentions["items"][:3])
    assert any(i["objet"] == "doc:O-40-060-02" and i["date"] == "1545-04-25" for i in mentions["items"])
    objet = await call("get_objet", {"objet": "doc:O-40-060-02", "versions": ["3b"]})
    assert objet["cite_as"] == "RC 40, f. 95" and "vin de Tournon" in objet["text"]["3b"]
    assert "six sous le quarteron" in objet["text"]["3b"] and "six sous le quarteron" in SYSTEM_PROMPT


async def test_few_shot_example_3_still_matches_the_data():
    query = ("SELECT (COUNT(?s) AS ?n) WHERE { ?s a rc:Seance ; rc:date ?d . "
             "FILTER(?d >= '1547-03-01'^^xsd:date && ?d <= '1547-03-31'^^xsd:date) }")  # fmt: skip
    assert query in SYSTEM_PROMPT
    assert (await call("sparql_query", {"query": query}))["rows"] == [{"n": "19"}]
