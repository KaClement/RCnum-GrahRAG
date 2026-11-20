"""Person graph shown under an answer: only when the question names indexed persons."""

from __future__ import annotations

import asyncio
import logging

from .tools import Toolbox

log = logging.getLogger("rcnum.agent")

MAX_SURNAME_INDIVIDUALS = 5  # a surname alone is shown only when it designates few people


async def person_graph(toolbox: Toolbox, question: str, sources: list[dict], timeout: float = 10.0) -> dict | None:
    """{type: graph, persons, nodes, edges} or None. Never fails the answer."""
    try:
        return await asyncio.wait_for(_build(toolbox, question, sources), timeout)
    except Exception:  # the graph is a bonus: log and move on
        log.warning("person graph failed", exc_info=True)
        return None


async def _build(toolbox: Toolbox, question: str, sources: list[dict]) -> dict | None:
    if not toolbox.schema("find_persons_in_text") or not toolbox.schema("get_person_graph"):
        return None
    found = await toolbox.call("find_persons_in_text", {"text": question})
    if not found.ok or not isinstance(found.data, dict):
        return None
    entities = [p["iri"] for p in found.data.get("persons", [])]
    entities += [
        s["iri"] for s in found.data.get("surnames", []) if 0 < s.get("individuals", 0) <= MAX_SURNAME_INDIVIDUALS
    ]
    if not entities:
        return None
    cited = [s["objet"] for s in sources if s.get("cited")] or [s["objet"] for s in sources]
    graph = await toolbox.call(
        "get_person_graph", {"entities": entities[:3], "max_mentions": 6, "prefer_objets": cited[:20]}
    )
    if not graph.ok or not isinstance(graph.data, dict) or len(graph.data.get("nodes", [])) < 2:
        return None
    names = [p["label"] for p in found.data.get("persons", [])] + [
        s["label"] for s in found.data.get("surnames", []) if s["iri"] in entities
    ]
    return {"type": "graph", "persons": names, **graph.data}
