"""Retrieval evaluation: the MCP tools on the generated development set, without any LLM.

If retrieval misses the right entry, no prompt can save the answer, and it can be measured for
free. Metrics per item kind: recall@1, recall@5, recall@10 and the mean reciprocal rank.
"""

from __future__ import annotations

from ..agent.config import Settings
from ..agent.tools import open_toolbox
from . import report
from .devset import Item, generate


def _found(item: Item, data: object) -> list[str]:
    if not isinstance(data, dict):
        return []
    rows = data.get("matches") if item.tool == "search_entities" else data.get("results")
    key = "iri" if item.tool == "search_entities" else "objet"
    return [r.get(key) for r in rows or []]


async def run(settings: Settings | None = None) -> int:
    settings = settings or Settings()
    items = [i for i in generate(settings.sparql_endpoint) if i.tool]
    results = []
    async with open_toolbox(settings) as toolbox:
        for item in items:
            outcome = await toolbox.call(item.tool, item.arguments)
            found = _found(item, outcome.data) if outcome.ok else []
            rank = found.index(item.expected) + 1 if item.expected in found else None
            results.append({"id": item.id, "kind": item.kind, "ok": outcome.ok, "rank": rank, "ms": outcome.ms,
                            "expected": item.expected, "arguments": item.arguments})  # fmt: skip

    metrics: dict[str, dict[str, float]] = {}
    for kind in dict.fromkeys(r["kind"] for r in results):
        rows = [r for r in results if r["kind"] == kind]
        ranks = [r["rank"] for r in rows]
        metrics[kind] = {
            "n": len(rows),
            "recall@1": sum(1 for x in ranks if x == 1) / len(rows),
            "recall@5": sum(1 for x in ranks if x and x <= 5) / len(rows),
            "recall@10": sum(1 for x in ranks if x and x <= 10) / len(rows),
            "mrr": sum(1 / x for x in ranks if x) / len(rows),
            "errors": sum(1 for r in rows if not r["ok"]),
        }
    failures = report.check(metrics, report.thresholds("retrieval"))
    report.write("retrieval", {"metrics": metrics, "failures": failures, "items": results},
                 report.markdown("Retrieval (MCP tools, generated dev set)", metrics, failures))  # fmt: skip
    return 1 if failures else 0
