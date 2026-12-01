"""Where Claude runs and how often it may be called.

    make_client(settings)   Claude API (ANTHROPIC_API_KEY) or Amazon Bedrock (AWS credentials: instance role,
                            profile or environment; region from AWS_REGION). Same SDK, same message types.
    model_options(settings) the thinking / effort parameters the model accepts
    CallBudget              model calls per minute for the whole process, shared by every visitor

Bedrock and Claude Haiku 4.5: the SDK stays below 2.0 (pyproject.toml), whose Bedrock client sends the API
version Bedrock accepts for models older than Claude 4.7.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any

import anthropic

from .config import PROVIDERS, Settings


def make_client(settings: Settings) -> Any:
    if settings.provider == "anthropic":
        return anthropic.AsyncAnthropic(max_retries=settings.llm_max_retries)
    if settings.provider == "bedrock":
        from anthropic.lib.bedrock import AsyncAnthropicBedrock  # needs the "bedrock" extra (boto3) to sign requests

        return AsyncAnthropicBedrock(max_retries=settings.llm_max_retries)
    raise ValueError(f"unknown RCNUM_LLM_PROVIDER {settings.provider!r}; expected one of {PROVIDERS}")


def model_options(settings: Settings) -> dict[str, Any]:
    """Thinking and effort. Current models: adaptive thinking with a summary, effort level. Legacy models
    (Haiku 4.5 ...): no effort parameter (400), thinking only with an explicit budget."""
    if not settings.legacy_model:
        return {"thinking": {"type": "adaptive", "display": "summarized"}, "output_config": {"effort": settings.effort}}
    if settings.thinking_budget > 0:
        return {"thinking": {"type": "enabled", "budget_tokens": max(1024, settings.thinking_budget)}}
    return {}


class BudgetExhausted(Exception):
    """No model-call slot freed up within the allowed wait."""


class CallBudget:
    """Sliding one-minute window of model calls for the whole process (0 = unlimited).

    `acquire` waits for a free slot instead of failing at once: a burst of questions then means slower
    answers, not errors. Waiters are served in arrival order. In-process, like the other limits: one budget
    per agent replica, so with N replicas give each 1/N of the account quota.
    """

    def __init__(self, per_minute: int, max_wait: float = 90.0) -> None:
        self.per_minute, self.max_wait = per_minute, max_wait
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()

    def _wait_time(self, now: float) -> float:
        while self._calls and now - self._calls[0] >= 60:
            self._calls.popleft()
        return 0.0 if len(self._calls) < self.per_minute else 60 - (now - self._calls[0])

    async def acquire(self) -> float:
        """Take a slot; returns the seconds waited. Raises BudgetExhausted past max_wait."""
        if self.per_minute <= 0:
            return 0.0
        started = time.monotonic()
        async with self._lock:  # FIFO: the first waiter gets the next free slot
            while (wait := self._wait_time(time.monotonic())) > 0:
                if time.monotonic() - started + wait > self.max_wait:
                    raise BudgetExhausted
                await asyncio.sleep(wait)
            self._calls.append(time.monotonic())
        return time.monotonic() - started
