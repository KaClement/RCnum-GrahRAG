"""The agent: one Claude model, the MCP tools, a streaming tool-use loop.

Each run yields events (plain dicts, sent to the browser as NDJSON):

  start        {model}
  thinking     {step, text}            summarized reasoning, streamed
  text         {step, text}            answer text, streamed (also short notes before tool calls)
  step_reset   {step}                  discard the streamed text/thinking of this step (it is re-run)
  tool_call    {step, id, name, input}
  tool_result  {step, id, name, ok, ms, queries, data | text}   queries: SPARQL queries sent (or null)
  final        {answer, sources, steps, stop_reason, usage}
  error        {message}
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from collections.abc import AsyncIterator
from typing import Any

import anthropic
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import Span, StatusCode

from ..telemetry import clip
from .config import Settings
from .llm import BudgetExhausted, CallBudget, model_options
from .messages import message
from .prompts import CONTEXT_LIMIT_NOTICE, STEP_LIMIT_NOTICE, SYSTEM_PROMPT
from .tools import Toolbox, ToolOutcome, validate_arguments

log = logging.getLogger("rcnum.agent")
# Spans follow the OpenTelemetry GenAI conventions (MLflow maps them to CHAT_MODEL / TOOL spans).
# They are started with an explicit parent context and never made current across a `yield`.
tracer = trace.get_tracer("rcnum.agent")

FALLBACK_BETA = "server-side-fallback-2026-07-01"
UI_PREVIEW_CHARS = 6000
# Tools whose results are knowledge from the graph (get_graph_schema only describes the model).
EVIDENCE_TOOLS = frozenset({"search_registers", "get_sessions", "get_objet", "find_mentions", "describe_entity",
                            "sparql_query", "search_entities", "get_person_graph"})  # fmt: skip
REFUSAL_ANSWER = message("refusal")
BUSY_MESSAGE = message("busy")
# Language of the answer chosen in the interface, sent after the question (the system prompt stays the same,
# so its cache is shared by both languages). Without it the model answers in the language of the question.
ANSWER_LANGUAGE = {"fr": "français", "en": "anglais (English)"}


def question_content(question: str, language: str | None) -> str | list[dict]:
    if language not in ANSWER_LANGUAGE:
        return question
    tag = f"<langue_de_reponse>{ANSWER_LANGUAGE[language]}</langue_de_reponse>"
    return [{"type": "text", "text": question}, {"type": "text", "text": tag}]


# The system prompt carries its own cache breakpoint: tools + system (about 5,400 tokens) are then shared by
# every question, while the top-level `cache_control` caches the growing conversation within one question.
# Two breakpoints of the four allowed; Haiku 4.5 caches only prefixes of 4,096 tokens or more.
SYSTEM_BLOCKS = [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}]
_PROVENANCE_TAG = re.compile(r"\s*<sources_consultees>.*?(</sources_consultees>|$)", re.DOTALL)
# The model ends its answer with the objets it relied on; the tag is stripped before display.
_USED_TAG = re.compile(r"\s*<sources_utilisees>(.*?)(</sources_utilisees>|$)", re.DOTALL)


def split_used_sources(answer: str) -> tuple[str, set[str]]:
    """Remove the <sources_utilisees> tag from the answer; return the answer and the objet ids it lists."""
    used: set[str] = set()
    for match in _USED_TAG.finditer(answer):
        used.update(x.strip() for x in re.split(r"[;,\s]+", match.group(1)) if x.strip())
    return _USED_TAG.sub("", answer).strip(), used


def provenance_note(sources: list[dict] | None) -> str:
    """Appended to earlier answers in the history so the model knows they were researched."""
    items = [
        " ".join(
            x for x in (s.get("objet"), f"({s['cite_as']}, {s.get('date') or '?'})" if s.get("cite_as") else "") if x
        )
        for s in sources or []
        if s.get("objet")
    ]
    return f"\n\n<sources_consultees>{'; '.join(items)}</sources_consultees>"


def strip_provenance(answer: str) -> str:
    return _PROVENANCE_TAG.sub("", answer).strip()


def history_messages(history: list[dict] | None, limit: int) -> list[dict]:
    """Previous turns as plain text messages: user/assistant, alternating, starting with user."""
    turns = [
        {
            "role": m["role"],
            "content": strip_provenance(str(m["content"])[:8000])
            + (provenance_note(m.get("sources")) if m["role"] == "assistant" else ""),
        }
        for m in (history or [])
        if m.get("role") in ("user", "assistant") and str(m.get("content", "")).strip()
    ]
    cleaned: list[dict] = []
    for m in turns:
        if not cleaned and m["role"] != "user":
            continue
        if cleaned and cleaned[-1]["role"] == m["role"]:
            # Two questions in a row: the earlier one got no answer (error, cancelled). Keep the one
            # the following answer belongs to.
            cleaned[-1] = m
            continue
        cleaned.append(m)
    if cleaned and cleaned[-1]["role"] == "user":  # the new question is the next user turn
        cleaned.pop()
    cleaned = cleaned[-limit:]  # trimmed after pairing, so a cut never splits a question from its answer
    if cleaned and cleaned[0]["role"] != "user":
        cleaned = cleaned[1:]
    return cleaned


def _preferred(versions: dict) -> str | None:
    """Modernised text first, raw transcription last."""
    for version in ("3b", "unspecified", "4", "1"):
        if versions.get(version):
            return versions[version]
    return next(iter(versions.values()), None)


def _source(data: Any) -> dict | None:
    if not isinstance(data, dict) or "objet" not in data:
        return None
    heading = data.get("heading") or {}
    return {
        "objet": data["objet"],
        "date": data.get("date"),
        "folio": data.get("folio"),
        "cite_as": data.get("cite_as"),
        "heading": _preferred(heading) if isinstance(heading, dict) else heading,
    }


def _preview(outcome: ToolOutcome) -> dict:
    if outcome.data is not None and len(outcome.text) <= UI_PREVIEW_CHARS:
        return {"data": outcome.data}
    return {"text": outcome.text[:UI_PREVIEW_CHARS]}


def _next_input_tokens(usage: Any, results: list[dict]) -> int:
    """Input tokens of the next call: this call's prompt and output, plus the new tool results
    (about 3 characters per token for French text and JSON, on the safe side)."""
    sent = sum(getattr(usage, k, None) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                                       "cache_creation_input_tokens", "output_tokens"))  # fmt: skip
    return sent + sum(len(str(r.get("content", ""))) for r in results) // 3


def _add_usage(total: Counter, usage: Any) -> None:
    for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
        total[key] += getattr(usage, key, None) or 0


async def run_agent(
    client: anthropic.AsyncAnthropic,
    toolbox: Toolbox,
    question: str,
    settings: Settings,
    history: list[dict] | None = None,
    trace_context: Context | None = None,
    budget: CallBudget | None = None,
    language: str | None = None,
) -> AsyncIterator[dict]:
    messages: list[dict] = [
        *history_messages(history, settings.max_history_messages),
        {"role": "user", "content": question_content(question, language)},
    ]
    usage: Counter = Counter()
    sources: dict[str, dict] = {}
    evidence: list[str] = []  # successful calls that returned graph data
    force_final = False  # set when the context budget is reached: the next call must answer
    extra: dict[str, Any] = {"betas": [FALLBACK_BETA], "fallbacks": "default"} if settings.fallbacks else {}
    yield {"type": "start", "model": settings.model}

    for step in range(1, settings.max_steps + 1):
        params: dict[str, Any] = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            "system": SYSTEM_BLOCKS,
            "tools": toolbox.definitions,
            "messages": messages,
            **model_options(settings),
            "cache_control": {"type": "ephemeral"},
            **extra,
        }
        if step == settings.max_steps or force_final:
            params["tool_choice"] = {"type": "none"}

        response = None
        span = _chat_span(settings, step, trace_context)
        try:
            for attempt in range(3):
                if budget is not None:
                    try:
                        if waited := await budget.acquire():
                            span.set_attribute("rcnum.budget_wait_ms", int(waited * 1000))
                    except BudgetExhausted:
                        log.warning("model-call budget exhausted at step %s", step)
                        yield {"type": "error", "message": message("busy", language)}
                        return
                try:
                    async with client.beta.messages.stream(**params) as stream:
                        async for event in stream:
                            if event.type == "text":
                                yield {"type": "text", "step": step, "text": event.text}
                            elif event.type == "thinking":
                                yield {"type": "thinking", "step": step, "text": event.thinking}
                        response = await stream.get_final_message()
                    break
                except ValueError:
                    # Streamed tool input the SDK could not parse: no tool_use id to answer, re-issue the turn.
                    log.warning("unparseable tool input at step %s (attempt %s)", step, attempt + 1)
                    span.add_event("step_reset", {"attempt": attempt + 1})
                    yield {"type": "step_reset", "step": step}
        finally:
            _end_chat_span(span, response)
        if response is None:
            yield {"type": "error", "message": message("invalid_tool_call", language)}
            return

        _add_usage(usage, response.usage)
        messages.append({"role": "assistant", "content": response.content})
        tool_uses = [b for b in response.content if b.type == "tool_use"]

        if response.stop_reason == "refusal":
            yield _final(message("refusal", language), sources, step, "refusal", usage, evidence)
            return
        if response.stop_reason == "max_tokens" and tool_uses:
            yield {"type": "error", "message": message("truncated", language)}
            return
        if response.stop_reason == "pause_turn":
            continue
        if not tool_uses:
            answer, used = split_used_sources(
                strip_provenance("".join(b.text for b in response.content if b.type == "text"))
            )
            yield _final(answer, sources, step, response.stop_reason, usage, evidence, used)
            return

        for block in tool_uses:
            yield {"type": "tool_call", "step": step, "id": block.id, "name": block.name, "input": block.input}

        async def execute(block: Any, step: int = step) -> ToolOutcome:
            # Current inside this task only (no yield here), so the MCP client span nests under it.
            with tracer.start_as_current_span(
                f"execute_tool {block.name}",
                context=trace_context,
                attributes={
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": block.name,
                    "gen_ai.tool.call.id": block.id,
                    "gen_ai.tool.call.arguments": clip(block.input),
                    "rcnum.step": step,
                },
            ) as tool_span:
                problem = validate_arguments(block.input, toolbox.schema(block.name))
                if problem:
                    outcome = ToolOutcome(ok=False, text=problem, data=None, ms=0)
                else:
                    outcome = await toolbox.call(block.name, block.input)
                tool_span.set_attributes({"gen_ai.tool.call.result": clip(outcome.text), "rcnum.tool.ok": outcome.ok,
                                          "rcnum.tool.ms": outcome.ms})  # fmt: skip
                if outcome.queries is not None:
                    tool_span.set_attribute("rcnum.sparql_queries", outcome.queries)
                if not outcome.ok:
                    tool_span.set_status(StatusCode.ERROR, "tool error")
                return outcome

        outcomes = await asyncio.gather(*(execute(b) for b in tool_uses))
        results: list[dict] = []
        for block, outcome in zip(tool_uses, outcomes, strict=True):
            if outcome.ok and block.name == "get_objet" and (src := _source(outcome.data)):
                sources.setdefault(src["objet"], src)
            if outcome.ok and block.name in EVIDENCE_TOOLS:
                evidence.append(block.name)
            yield {"type": "tool_result", "step": step, "id": block.id, "name": block.name, "ok": outcome.ok,
                   "ms": outcome.ms, "queries": outcome.queries, **_preview(outcome)}  # fmt: skip
            result: dict[str, Any] = {"type": "tool_result", "tool_use_id": block.id, "content": outcome.text}
            if not outcome.ok:
                result["is_error"] = True
            results.append(result)
        if step == settings.max_steps - 1:
            results.append({"type": "text", "text": STEP_LIMIT_NOTICE})
        elif (estimate := _next_input_tokens(response.usage, results)) > settings.context_budget:
            log.info("context budget reached at step %s (~%s input tokens next): forcing the answer", step, estimate)
            results.append({"type": "text", "text": CONTEXT_LIMIT_NOTICE})
            force_final = True
        messages.append({"role": "user", "content": results})

    yield {"type": "error", "message": message("max_steps", language)}


def _chat_span(settings: Settings, step: int, parent: Context | None) -> Span:
    return tracer.start_span(
        f"chat {settings.model}",
        context=parent,
        attributes={
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "aws.bedrock" if settings.provider == "bedrock" else "anthropic",
            "gen_ai.request.model": settings.model,
            "rcnum.step": step,
            "rcnum.effort": settings.effort,
        },
    )


def _end_chat_span(span: Span, response: Any) -> None:
    """Token usage, stop reason and output of one model call; ERROR when no response came back."""
    if response is None:
        span.set_status(StatusCode.ERROR, "no response")
        span.end()
        return
    u = response.usage
    cache_read = getattr(u, "cache_read_input_tokens", None) or 0
    cache_write = getattr(u, "cache_creation_input_tokens", None) or 0
    parts: list[dict] = []
    for block in response.content:
        if block.type == "text":
            parts.append({"type": "text", "content": block.text})
        elif block.type == "tool_use":
            parts.append({"type": "tool_call", "id": block.id, "name": block.name, "arguments": block.input})
    span.set_attributes({
        "gen_ai.response.model": getattr(response, "model", "") or "",
        "gen_ai.response.finish_reasons": [response.stop_reason or ""],
        # GenAI conventions: input_tokens includes the cached tokens, which are also reported apart.
        "gen_ai.usage.input_tokens": (u.input_tokens or 0) + cache_read + cache_write,
        "gen_ai.usage.output_tokens": u.output_tokens or 0,
        "gen_ai.usage.cache_read.input_tokens": cache_read,
        "gen_ai.usage.cache_creation.input_tokens": cache_write,
        "gen_ai.output.messages": clip([{"role": "assistant", "parts": parts}]),
    })  # fmt: skip
    if response.stop_reason == "refusal":
        span.set_status(StatusCode.ERROR, "refusal")
    span.end()


def _final(
    answer: str,
    sources: dict[str, dict],
    steps: int,
    stop_reason: str | None,
    usage: Counter,
    evidence: list[str],
    used: set[str] | None = None,
) -> dict:
    """`grounded`: the answer was produced after reading data from the graph in this turn.

    `cited`: the objet is listed in the answer's <sources_utilisees> tag, or (older style) its
    `cite_as` appears in the text.
    """
    used = used or set()
    listed = [
        {**s, "cited": s["objet"] in used or (bool(s["cite_as"]) and s["cite_as"] in answer)} for s in sources.values()
    ]
    listed.sort(key=lambda s: (not s["cited"], s["date"] or ""))
    return {"type": "final", "answer": answer, "sources": listed, "steps": steps, "stop_reason": stop_reason,
            "grounded": bool(evidence), "usage": dict(usage)}  # fmt: skip
