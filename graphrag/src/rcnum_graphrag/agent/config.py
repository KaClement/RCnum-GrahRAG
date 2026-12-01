"""Agent settings, read from the environment once at startup."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

# Models that accept the server-side refusal fallback (`fallbacks: "default"`); others reject the parameter.
FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")
# Where Claude runs: the Claude API (ANTHROPIC_API_KEY) or Amazon Bedrock (AWS credentials, e.g. an instance role).
PROVIDERS = ("anthropic", "bedrock")
# Models from before adaptive thinking and effort: they take `thinking: {type: enabled, budget_tokens}` and
# reject `output_config.effort`. Matched in Claude API ids and Bedrock ids ("eu.anthropic.claude-haiku-4-5-...").
LEGACY_MODELS = ("haiku-4-5", "sonnet-4-5", "opus-4-5", "claude-3")


def is_legacy_model(model: str) -> bool:
    return any(m in model for m in LEGACY_MODELS)


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def _fallbacks_default() -> bool:
    if _env("RCNUM_LLM_PROVIDER", "anthropic") != "anthropic":
        return False  # a Claude API feature: Bedrock rejects the beta
    setting = _env("RCNUM_AGENT_FALLBACKS", "auto")
    if setting == "auto":
        return _env("RCNUM_AGENT_MODEL", "claude-haiku-5-5") in FALLBACK_MODELS
    return setting != "off"


def _int(name: str, default: str) -> int:
    return int(_env(name, default))


@dataclass(frozen=True)
class Settings:
    # Claude: provider "anthropic" (ANTHROPIC_API_KEY, read by the SDK) or "bedrock" (AWS credentials and
    # AWS_REGION; the model is then a Bedrock id such as "eu.anthropic.claude-haiku-4-5-20251001-v1:0").
    provider: str = field(default_factory=lambda: _env("RCNUM_LLM_PROVIDER", "anthropic"))
    model: str = field(default_factory=lambda: _env("RCNUM_AGENT_MODEL", "claude-haiku-5-5"))
    effort: str = field(default_factory=lambda: _env("RCNUM_AGENT_EFFORT", "low"))  # low (latency) ... max
    # Legacy models only (no adaptive thinking): thinking budget in tokens, 0 = no thinking (min. 1024).
    thinking_budget: int = field(default_factory=lambda: _int("RCNUM_AGENT_THINKING_BUDGET", "0"))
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
    # Model calls per minute for this process, all visitors together (0 = off). A question makes one call per
    # step. Set it below the account quota when the quota is low or shared (Bedrock: 10/min for Haiku 4.5,
    # shared with the other app on the host); a call past the budget waits for a slot, up to llm_wait_seconds.
    llm_calls_per_minute: int = field(default_factory=lambda: _int("RCNUM_LLM_CALLS_PER_MINUTE", "0"))
    llm_wait_seconds: int = field(default_factory=lambda: _int("RCNUM_LLM_WAIT_SECONDS", "90"))
    llm_max_retries: int = field(default_factory=lambda: _int("RCNUM_LLM_MAX_RETRIES", "4"))  # 429/5xx, backoff
    # Answer cache: first questions of a conversation (no history), keyed on the normalised question, the model
    # and the data release. SQLite file; empty = off. Entries expire after answer_cache_ttl_hours.
    answer_cache_path: str = field(default_factory=lambda: _env("RCNUM_ANSWER_CACHE", ""))
    answer_cache_ttl_hours: int = field(default_factory=lambda: _int("RCNUM_ANSWER_CACHE_TTL_HOURS", "168"))
    answer_cache_max_entries: int = field(default_factory=lambda: _int("RCNUM_ANSWER_CACHE_MAX_ENTRIES", "5000"))
    kg_release: str = field(default_factory=lambda: _env("KG_RELEASE", ""))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(o for o in _env("RCNUM_CORS_ORIGINS", "").split(",") if o)
    )

    @property
    def legacy_model(self) -> bool:
        return is_legacy_model(self.model)
