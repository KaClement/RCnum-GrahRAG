"""Agent settings, read from the environment once at startup."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

# Models that accept the server-side refusal fallback (`fallbacks: "default"`); others reject the parameter.
FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def _fallbacks_default() -> bool:
    setting = _env("RCNUM_AGENT_FALLBACKS", "auto")
    if setting == "auto":
        return _env("RCNUM_AGENT_MODEL", "claude-haiku-5-5") in FALLBACK_MODELS
    return setting != "off"


@dataclass(frozen=True)
class Settings:
    # Claude (ANTHROPIC_API_KEY is read by the SDK itself)
    model: str = field(default_factory=lambda: _env("RCNUM_AGENT_MODEL", "claude-haiku-5-5"))
    effort: str = field(default_factory=lambda: _env("RCNUM_AGENT_EFFORT", "low"))  # low (latency) ... max
    fallbacks: bool = field(default_factory=_fallbacks_default)  # auto: on only where supported
    max_tokens: int = 64000  # streaming, so no HTTP timeout concern
    max_steps: int = field(default_factory=lambda: int(_env("RCNUM_AGENT_MAX_STEPS", "10")))
    tool_result_chars: int = 30000  # cap per tool result sent back to the model
    # Input tokens per model call above which the agent must answer with what it has read. Haiku 5.5 bills
    # prompts over 100K tokens at 5x the rate; the margin covers the last tool results and the answer.
    context_budget: int = field(default_factory=lambda: int(_env("RCNUM_AGENT_CONTEXT_BUDGET", "80000")))
    # MCP server: Streamable HTTP when set, otherwise the server runs in-process
    mcp_url: str | None = field(default_factory=lambda: os.environ.get("RCNUM_MCP_URL") or None)
    mcp_api_key: str | None = field(default_factory=lambda: os.environ.get("RCNUM_MCP_API_KEY") or None)
    sparql_endpoint: str = field(
        default_factory=lambda: _env("RCNUM_SPARQL_ENDPOINT", "http://localhost:3030/rcnum/sparql")
    )
    # Web API
    max_question_chars: int = 2000
    max_history_messages: int = 10
    rate_limit_per_minute: int = field(default_factory=lambda: int(_env("RCNUM_AGENT_RATE_LIMIT", "5")))
    # Daily question budgets (UTC day, 0 = off): a ceiling on API spend whatever the traffic.
    daily_limit: int = field(default_factory=lambda: int(_env("RCNUM_AGENT_DAILY_LIMIT", "2000")))
    daily_limit_per_visitor: int = field(default_factory=lambda: int(_env("RCNUM_AGENT_DAILY_VISITOR_LIMIT", "100")))
    max_concurrent_runs: int = field(default_factory=lambda: int(_env("RCNUM_AGENT_CONCURRENCY", "8")))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(o for o in _env("RCNUM_CORS_ORIGINS", "").split(",") if o)
    )
