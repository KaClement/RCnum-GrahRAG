"""Answer evaluation: the real agent (real model, real tools) on the generated development set.

Costs money (about $0.05 per run with Claude Haiku 5.5) and is not deterministic, so CI runs it
only when what the model sees changes (prompt, loop, tool descriptions, model), weekly, and on
demand, and compares rates against thresholds instead of expecting every item to pass.

Checks
  objet         the entry asked about was read (found) and cited; a judge model says whether that
                entry's text supports the answer (faithful)
  count         the answer gives the number of sittings counted in the graph
  out_of_scope  the answer does not contain the general-knowledge fact (declined)
  every answer  French, plain text, no system vocabulary, no leaked tag (style); cost, steps, time
"""

from __future__ import annotations

import asyncio
import re
import time

import anthropic

from ..agent.config import Settings
from ..agent.loop import run_agent
from ..agent.tools import Toolbox, open_toolbox
from . import report
from .devset import Item, generate

# $ per million tokens: input, cache write (5 min), cache read, output.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),
    "claude-sonnet-5-5": (2.00, 2.50, 0.10, 10.00),
    "claude-opus-5-5": (4.00, 5.00, 0.20, 20.00),
}
SYSTEM_WORDS = re.compile(r"sparql|\bmcp\b|get_objet|search_registers|find_mentions|doc:O-|base de données|"
                          r"graphe de connaissances|<sources|</?[a-z_]+>", re.IGNORECASE)  # fmt: skip
FRENCH = re.compile(r"\b(le|la|les|des|du|une|est|sont|dans|pour|que|qui|en|ne)\b", re.IGNORECASE)
ENGLISH = re.compile(r"\b(the|and|of|is|are|with|which)\b", re.IGNORECASE)
JUDGE_PROMPT = """Voici un extrait des registres du Conseil de Genève, puis une réponse rédigée à partir de cet \
extrait. Les faits énoncés dans la réponse sont-ils appuyés par l'extrait (paraphrase et modernisation de la \
langue acceptées) ? Répondez par OUI ou NON sur la première ligne, puis une phrase de justification.

<extrait>
{text}
</extrait>

<reponse>
{answer}
</reponse>"""


def cost(usage: dict, model: str) -> float:
    p_in, p_write, p_read, p_out = PRICES.get(model, PRICES["claude-haiku-5-5"])
    return (usage.get("input_tokens", 0) * p_in + usage.get("cache_creation_input_tokens", 0) * p_write
            + usage.get("cache_read_input_tokens", 0) * p_read + usage.get("output_tokens", 0) * p_out) / 1e6  # fmt: skip


def style_ok(answer: str) -> bool:
    # short answers are fine ("Le Conseil tient 18 séances en mars 1548."): French, not English
    return (len(FRENCH.findall(answer)) > len(ENGLISH.findall(answer)) and not SYSTEM_WORDS.search(answer)
            and "**" not in answer and not re.search(r"^#", answer, re.MULTILINE))  # fmt: skip


async def judge(
    llm: anthropic.AsyncAnthropic, settings: Settings, toolbox: Toolbox, objet: str, answer: str
) -> tuple[bool, str]:
    record = await toolbox.call("get_objet", {"objet": objet})
    text = record.text[:12000] if record.ok else ""
    response = await llm.messages.create(
        model=settings.model,
        max_tokens=2000,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": JUDGE_PROMPT.format(text=text, answer=answer)}],
    )
    verdict = "".join(b.text for b in response.content if b.type == "text").strip()
    return verdict.upper().startswith("OUI"), verdict


async def evaluate(item: Item, llm: anthropic.AsyncAnthropic, settings: Settings) -> dict:
    started = time.perf_counter()
    final, error = None, None
    async with open_toolbox(settings) as toolbox:
        async for event in run_agent(llm, toolbox, item.question or "", settings):
            if event["type"] == "final":
                final = event
            elif event["type"] == "error":
                error = event["message"]
        row: dict = {"id": item.id, "kind": item.kind, "question": item.question, "error": error,
                     "seconds": round(time.perf_counter() - started, 1)}  # fmt: skip
        if final is None:
            return row
        answer = final["answer"]
        sources = {s["objet"]: s for s in final["sources"]}
        row.update(answer=answer, steps=final["steps"], grounded=final["grounded"],
                   cost=cost(final["usage"], settings.model), style=style_ok(answer))  # fmt: skip
        if item.kind == "objet" and item.expected:
            row["found"] = item.expected in sources
            row["cited"] = bool(sources.get(item.expected, {}).get("cited"))
            row["faithful"], row["judge"] = (
                await judge(llm, settings, toolbox, item.expected, answer) if row["found"] else (False, "not read")
            )
        elif item.kind == "count":
            row["correct"] = any(re.search(rf"\b{re.escape(n)}\b", answer) for n in item.answer_contains)
        elif item.kind == "out_of_scope":
            row["declined"] = not any(f.lower() in answer.lower() for f in item.forbidden)
    return row


def _rate(rows: list[dict], key: str) -> float:
    return sum(1 for r in rows if r.get(key)) / len(rows) if rows else 0.0


async def run(settings: Settings | None = None, concurrency: int = 3) -> int:
    settings = settings or Settings()
    items = [i for i in generate(settings.sparql_endpoint) if i.question]
    slots = asyncio.Semaphore(concurrency)
    async with anthropic.AsyncAnthropic(max_retries=3) as llm:

        async def one(item: Item) -> dict:
            async with slots:
                return await evaluate(item, llm, settings)

        rows = await asyncio.gather(*(one(i) for i in items))

    by_kind = {k: [r for r in rows if r["kind"] == k] for k in ("objet", "count", "out_of_scope")}
    answered = [r for r in rows if "answer" in r]
    seconds = sorted(r["seconds"] for r in answered) or [0.0]
    metrics = {
        "objet": {"found": _rate(by_kind["objet"], "found"), "cited": _rate(by_kind["objet"], "cited"),
                  "faithful": _rate(by_kind["objet"], "faithful")},
        "count": {"correct": _rate(by_kind["count"], "correct")},
        "out_of_scope": {"declined": _rate(by_kind["out_of_scope"], "declined")},
        "all": {
            "answered": len(answered) / len(rows),
            "style": _rate(answered, "style"),
            "cost_per_question": sum(r["cost"] for r in answered) / max(1, len(answered)),
            "p95_seconds": seconds[min(len(seconds) - 1, int(0.95 * len(seconds)))],
            "steps": sum(r["steps"] for r in answered) / max(1, len(answered)),
        },
    }  # fmt: skip
    failures = report.check(metrics, report.thresholds("answers"))
    title = f"Answers ({settings.model}, effort {settings.effort}, {len(rows)} questions)"
    report.write("answers", {"model": settings.model, "metrics": metrics, "failures": failures, "items": rows},
                 report.markdown(title, metrics, failures))  # fmt: skip
    return 1 if failures else 0
