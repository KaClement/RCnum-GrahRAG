"""OpenTelemetry setup shared by the agent and the MCP server. Off unless configured.

Traces go to MLflow through its OTLP/HTTP ingestion endpoint (`<mlflow>/v1/traces`, MLflow >= 3.6).
Why OTLP rather than the MLflow SDK (`mlflow.anthropic.autolog`): the agent calls
`client.beta.messages.stream(...)` on the async client, and autolog patches the regular
`messages.create` path; with OTLP we emit the spans ourselves (GenAI semantic conventions, which
MLflow maps to its CHAT_MODEL / TOOL / AGENT span types and token usage), the MCP SDK adds its own
client/server spans and propagates the trace context in `_meta`, and the app needs no MLflow
dependency. Any other OTLP backend (Jaeger, Tempo, SigNoz...) works unchanged.

Enabled when OTEL_EXPORTER_OTLP_ENDPOINT (or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT) is set and the
`observability` extra is installed; OTEL_SDK_DISABLED=true turns it off. Without it, the
`opentelemetry-api` calls in the code (a dependency of the MCP SDK) are no-ops.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

log = logging.getLogger("rcnum.telemetry")

ATTR_TEXT_LIMIT = 4000  # long values (tool results, SPARQL) are truncated in span attributes


def setup_tracing(service_name: str) -> bool:
    """Install a tracer provider exporting over OTLP/HTTP. Returns whether tracing is on."""
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint or os.environ.get("OTEL_SDK_DISABLED", "").lower() == "true":
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        log.warning("OTLP endpoint set but the `observability` extra is not installed: tracing off")
        return False
    resource = Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", service_name)})
    provider = TracerProvider(resource=resource)
    # The exporter reads the endpoint and headers (x-mlflow-experiment-id) from the OTEL_* variables.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    log.info("tracing on: %s -> %s", service_name, endpoint)
    return True


def clip(value: Any, limit: int = ATTR_TEXT_LIMIT) -> str:
    """A span attribute string: JSON for structures, truncated."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + f"... [{len(text) - limit} more characters]"
