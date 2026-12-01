"""Prometheus metrics for the agent and the MCP server, served at /metrics.

No-ops when `prometheus_client` (the `observability` extra) is not installed, so the code can
record metrics unconditionally. Label values are bounded (outcomes, tool names, token kinds).
"""

from __future__ import annotations

from typing import Any

try:
    import prometheus_client as prom
except ImportError:  # pragma: no cover - depends on the installed extras
    prom = None

ENABLED = prom is not None

# Answer-time buckets around the service objectives (2 s first-text target, 30 s answer target).
SECONDS = (0.5, 1, 1.5, 2, 3, 5, 8, 13, 20, 30, 45, 60, 90, 120)


class _Noop:
    def labels(self, *args: Any, **kwargs: Any) -> _Noop:
        return self

    def inc(self, *args: Any, **kwargs: Any) -> None: ...
    def dec(self, *args: Any, **kwargs: Any) -> None: ...
    def set(self, *args: Any, **kwargs: Any) -> None: ...
    def observe(self, *args: Any, **kwargs: Any) -> None: ...


def _metric(kind: str, name: str, doc: str, labels: tuple[str, ...] = (), **kwargs: Any) -> Any:
    if prom is None:
        return _Noop()
    return getattr(prom, kind)(name, doc, labels, **kwargs)


# --- agent -----------------------------------------------------------------------------------------
QUESTIONS = _metric("Counter", "rcnum_agent_questions", "Questions answered, by outcome "
                    "(done, cached, refusal, error, cancelled).", ("outcome",))  # fmt: skip
ANSWER_CACHE = _metric("Counter", "rcnum_agent_answer_cache", "Answer cache lookups and writes (hit, miss, store).",
                       ("result",))  # fmt: skip
REJECTED = _metric("Counter", "rcnum_agent_rejected", "Questions refused before the agent ran (rate_limit, "
                   "daily_limit, daily_visitor_limit, busy, invalid).", ("reason",))  # fmt: skip
IN_FLIGHT = _metric("Gauge", "rcnum_agent_in_flight", "Agent runs in progress.")
ANSWER_SECONDS = _metric("Histogram", "rcnum_agent_answer_seconds", "Server time from the question to the final "
                         "event (answer complete, person graph included).", buckets=SECONDS)  # fmt: skip
FIRST_TEXT_SECONDS = _metric("Histogram", "rcnum_agent_first_text_seconds", "Server time from the question to the "
                             "first streamed text of the answer.", buckets=SECONDS)  # fmt: skip
MODEL_TURNS = _metric("Histogram", "rcnum_agent_model_turns", "Model calls per answer.",
                      buckets=(1, 2, 3, 4, 5, 6, 8, 10))  # fmt: skip
SPARQL_PER_ANSWER = _metric("Histogram", "rcnum_agent_sparql_queries", "SPARQL queries sent to the knowledge graph "
                            "per answer.", buckets=(0, 1, 2, 5, 10, 20, 30, 50, 75, 100, 150, 250))  # fmt: skip
TOOL_CALLS = _metric("Counter", "rcnum_agent_tool_calls", "Tool calls made by the agent.", ("tool", "ok"))
TOKENS = _metric("Counter", "rcnum_agent_tokens", "Model tokens by kind (input, output, cache_read, "
                 "cache_creation).", ("kind",))  # fmt: skip

# --- MCP server ------------------------------------------------------------------------------------
MCP_TOOL_CALLS = _metric("Counter", "rcnum_mcp_tool_calls", "MCP tool calls, by tool and outcome.", ("tool", "ok"))
MCP_TOOL_SECONDS = _metric("Histogram", "rcnum_mcp_tool_seconds", "MCP tool call duration.", ("tool",),
                           buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))  # fmt: skip
SPARQL_QUERIES = _metric("Counter", "rcnum_mcp_sparql_queries", "SPARQL queries sent to the endpoint.", ("ok",))
SPARQL_SECONDS = _metric("Histogram", "rcnum_mcp_sparql_seconds", "SPARQL query duration.",
                         buckets=(0.002, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))  # fmt: skip


def exposition() -> tuple[bytes, str] | None:
    """The /metrics body and content type, or None when Prometheus support is not installed."""
    if prom is None:
        return None
    return prom.generate_latest(), prom.CONTENT_TYPE_LATEST
