"""HTTP API for the web front end.

POST /api/ask      {question, history?} -> NDJSON event stream (see loop.py)
GET  /api/health   liveness ({status: ok}, nothing about the configuration)
GET  /metrics      Prometheus metrics (internal: the bundled nginx only proxies /api/)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import time
from collections import Counter, defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import anthropic
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from opentelemetry import trace
from opentelemetry.trace import Span, StatusCode
from pydantic import BaseModel, Field

from .. import metrics
from ..telemetry import clip, setup_tracing
from .config import Settings
from .graph import person_graph
from .loop import run_agent, tracer
from .tools import open_toolbox

log = logging.getLogger("rcnum.agent")


class HistorySource(BaseModel):
    objet: str = Field(pattern=r"^doc:[A-Za-z0-9_.-]{1,40}$")
    cite_as: str | None = Field(default=None, max_length=40)
    date: str | None = Field(default=None, max_length=10)


class Turn(BaseModel):
    role: str
    content: str = Field(max_length=20000)  # the agent keeps 8,000 characters per turn anyway
    sources: list[HistorySource] = Field(default_factory=list, max_length=20)


class AskRequest(BaseModel):
    question: str = Field(min_length=1)
    history: list[Turn] = Field(default_factory=list, max_length=40)


class RateLimiter:
    """Sliding one-minute window per client. In-process: one limiter per API replica."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        if self.per_minute <= 0:
            return True
        now = time.monotonic()
        if len(self._hits) > 10000:  # forget idle visitors so the table does not grow without bound
            for idle in [k for k, h in self._hits.items() if not h or now - h[-1] > 60]:
                del self._hits[idle]
        hits = self._hits[key]
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= self.per_minute:
            return False
        hits.append(now)
        return True


class DailyQuota:
    """Questions per UTC day: one budget for everyone and one per visitor. In-process, like RateLimiter."""

    def __init__(self, total: int, per_visitor: int) -> None:
        self.total, self.per_visitor = total, per_visitor
        self._day = ""
        self._count = 0
        self._visitors: Counter[str] = Counter()

    def _roll(self) -> None:
        today = datetime.now(UTC).date().isoformat()
        if today != self._day:
            self._day, self._count = today, 0
            self._visitors.clear()

    def exceeded(self, key: str) -> str | None:
        """'daily_limit' or 'daily_visitor_limit' when a budget is spent, otherwise None."""
        self._roll()
        if self.total > 0 and self._count >= self.total:
            return "daily_limit"
        if self.per_visitor > 0 and self._visitors[key] >= self.per_visitor:
            return "daily_visitor_limit"
        return None

    def record(self, key: str) -> None:
        self._roll()
        self._count += 1
        self._visitors[key] += 1


def client_key(request: Request) -> str:
    # Behind the bundled nginx, X-Real-IP is set from the TCP peer and cannot be spoofed.
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


def create_app(settings: Settings | None = None, llm: anthropic.AsyncAnthropic | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.llm = llm or anthropic.AsyncAnthropic(max_retries=3)
        yield
        await app.state.llm.close()

    app = FastAPI(title="RCnum agent", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST"],
                           allow_headers=["Content-Type"])  # fmt: skip
    limiter = RateLimiter(settings.rate_limit_per_minute)
    quota = DailyQuota(settings.daily_limit, settings.daily_limit_per_visitor)
    slots = asyncio.Semaphore(settings.max_concurrent_runs)

    @app.get("/api/health")
    async def health() -> dict:
        return {"status": "ok"}  # public: nothing about the configuration

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> Response:
        body = metrics.exposition()
        if body is None:
            raise HTTPException(404, "Prometheus support is not installed (observability extra).")
        return Response(content=body[0], media_type=body[1])

    @app.post("/api/ask")
    async def ask(body: AskRequest, request: Request) -> StreamingResponse:
        question = body.question.strip()
        if not question or len(question) > settings.max_question_chars:
            metrics.REJECTED.labels(reason="invalid").inc()
            raise HTTPException(422, f"La question doit faire entre 1 et {settings.max_question_chars} caractères.")
        visitor = client_key(request)
        if spent := quota.exceeded(visitor):
            metrics.REJECTED.labels(reason=spent).inc()
            raise HTTPException(429, "Le nombre de questions autorisé pour aujourd'hui est atteint. Revenez demain.")
        if not limiter.allow(visitor):
            metrics.REJECTED.labels(reason="rate_limit").inc()
            raise HTTPException(429, "Trop de questions en peu de temps. Réessayez dans une minute.")
        if slots.locked():
            metrics.REJECTED.labels(reason="busy").inc()
            raise HTTPException(503, "L'assistant est très sollicité. Réessayez dans un instant.")
        quota.record(visitor)
        history = [t.model_dump() for t in body.history]
        return StreamingResponse(
            _stream(request.app.state.llm, settings, question, history, slots),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


async def _stream(
    llm: anthropic.AsyncAnthropic, settings: Settings, question: str, history: list[dict], slots: asyncio.Semaphore
) -> AsyncIterator[bytes]:
    started = time.perf_counter()
    outcome = "cancelled"  # unless a final or error event is reached (client gone mid-answer)
    first_text: dict[int, float] = {}  # step -> first streamed text, for the time to the answer's first text
    question_attr = clip([{"role": "user", "parts": [{"type": "text", "content": question}]}])
    http_span = trace.get_current_span()  # the FastAPI server span when instrumented: MLflow's trace root
    root = tracer.start_span("invoke_agent rcnum", attributes={
        "gen_ai.operation.name": "invoke_agent",
        "gen_ai.agent.name": "rcnum",
        "gen_ai.provider.name": "anthropic",
        "gen_ai.request.model": settings.model,
        "gen_ai.input.messages": question_attr,
        "rcnum.effort": settings.effort,
        "rcnum.history_turns": len(history),
    })  # fmt: skip
    if http_span.is_recording():
        http_span.set_attribute("gen_ai.input.messages", question_attr)
    root_context = trace.set_span_in_context(root)
    metrics.IN_FLIGHT.inc()
    try:
        async with slots:
            try:
                async with open_toolbox(settings) as toolbox:
                    async for event in run_agent(llm, toolbox, question, settings, history, root_context):
                        kind = event["type"]
                        if kind == "text":
                            first_text.setdefault(event["step"], time.perf_counter())
                        elif kind == "step_reset":
                            first_text.pop(event["step"], None)
                        elif kind == "tool_result":
                            metrics.TOOL_CALLS.labels(tool=event["name"], ok=str(event["ok"]).lower()).inc()
                        elif kind == "error":
                            outcome = "error"
                            root.set_attribute("error.type", "agent_error")
                        elif kind == "final":
                            with trace.use_span(root, end_on_exit=False):  # no yield inside
                                graph = await person_graph(toolbox, question, event["sources"])
                            if graph:
                                yield (json.dumps(graph, ensure_ascii=False) + "\n").encode()
                            event["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
                            event["sparql_queries"] = toolbox.queries  # includes the person graph's queries
                            outcome = "refusal" if event["stop_reason"] == "refusal" else "done"
                            _record_answer(event, started, first_text, root, http_span)
                            log.info("answered in %s steps, %s ms, usage %s", event["steps"], event["elapsed_ms"],
                                     event["usage"])  # fmt: skip
                        yield (json.dumps(event, ensure_ascii=False, default=str) + "\n").encode()
            except Exception as exc:  # the stream has started: report errors in-band
                outcome = "error"
                log.exception("agent run failed")
                root.record_exception(exc)
                yield (json.dumps({"type": "error", "message": _user_message(exc)}, ensure_ascii=False) + "\n").encode()
    finally:
        metrics.IN_FLIGHT.dec()
        metrics.QUESTIONS.labels(outcome=outcome).inc()
        root.set_attribute("rcnum.outcome", outcome)
        if outcome in ("error", "refusal"):
            root.set_status(StatusCode.ERROR, outcome)
        root.end()


def _record_answer(event: dict, started: float, first_text: dict[int, float], root: Span, http_span: Span) -> None:
    """Metrics and span attributes of a completed answer."""
    metrics.ANSWER_SECONDS.observe(event["elapsed_ms"] / 1000)
    if (first := first_text.get(event["steps"])) is not None:  # the answer is the text of the last step
        metrics.FIRST_TEXT_SECONDS.observe(first - started)
        root.set_attribute("rcnum.first_text_ms", int((first - started) * 1000))
    metrics.MODEL_TURNS.observe(event["steps"])
    metrics.SPARQL_PER_ANSWER.observe(event["sparql_queries"])
    usage = event["usage"]
    for kind, key in (("input", "input_tokens"), ("output", "output_tokens"),
                      ("cache_read", "cache_read_input_tokens"), ("cache_creation", "cache_creation_input_tokens")):  # fmt: skip
        if usage.get(key):
            metrics.TOKENS.labels(kind=kind).inc(usage[key])
    answer_attr = clip([{"role": "assistant", "parts": [{"type": "text", "content": event["answer"]}]}])
    attributes = {
        "gen_ai.output.messages": answer_attr,
        "rcnum.steps": event["steps"],
        "rcnum.sparql_queries": event["sparql_queries"],
        "rcnum.elapsed_ms": event["elapsed_ms"],
        "rcnum.grounded": bool(event["grounded"]),
        "rcnum.sources_cited": sum(1 for s in event["sources"] if s.get("cited")),
    }
    root.set_attributes(attributes)
    if http_span.is_recording():
        http_span.set_attributes(attributes)


def _root_cause(exc: BaseException) -> BaseException:
    """The MCP client runs in a task group: errors arrive wrapped in (nested) ExceptionGroups."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def _user_message(exc: BaseException) -> str:
    exc = _root_cause(exc)
    if isinstance(exc, anthropic.AuthenticationError) or (
        isinstance(exc, TypeError) and "authentication method" in str(exc)
    ):
        return "Le service de langage n'est pas configuré (clé API absente ou invalide)."
    if isinstance(exc, anthropic.RateLimitError):
        return "Le service de langage est saturé. Réessayez dans un instant."
    if isinstance(exc, anthropic.APIStatusError) and exc.status_code >= 500:
        return "Le service de langage est momentanément indisponible."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Le service de langage est injoignable."
    return "Une erreur interne est survenue."


def main() -> None:
    parser = argparse.ArgumentParser(description="RCnum agent HTTP API")
    parser.add_argument("--host", default=os.environ.get("RCNUM_AGENT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("RCNUM_AGENT_PORT", "8080")))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log.warning("ANTHROPIC_API_KEY is not set: every question will fail")
    import uvicorn

    app = create_app()
    if setup_tracing("rcnum-agent"):
        _instrument_http(app)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", proxy_headers=False)


def _instrument_http(app: FastAPI) -> None:
    """A server span per request (the root of each MLflow trace). Health checks and scrapes are left out,
    and so are the per-chunk send spans of the NDJSON stream."""
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    except ImportError:
        return
    FastAPIInstrumentor.instrument_app(app, excluded_urls="api/health,metrics", exclude_spans=["receive", "send"])
