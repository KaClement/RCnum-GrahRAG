"""The agent's tools are the MCP server's tools, converted to Claude tool definitions."""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from mcp import Client

from .config import Settings

QUERY_COUNT_META = "rcnum/sparql_queries"  # set by the MCP server (mcp_server/server.py)


@dataclass
class ToolOutcome:
    ok: bool
    text: str  # what the model sees (capped)
    data: Any  # parsed JSON when the tool returned JSON (for the UI and sources)
    ms: int
    queries: int | None = None  # SPARQL queries the call sent to the endpoint, when the server reports it


class Toolbox:
    """One MCP session for the duration of an agent run."""

    def __init__(self, client: Client, settings: Settings) -> None:
        self._client = client
        self._settings = settings
        self.definitions: list[dict] = []
        self.queries = 0  # SPARQL queries sent by all calls of this session (agent tools and person graph)

    async def load(self) -> None:
        tools = (await self._client.list_tools()).tools
        # Sorted by name: a stable tool list keeps the prompt cache valid across runs.
        self.definitions = [
            {
                "name": t.name,
                "description": t.description or "",
                "input_schema": t.input_schema,
                "eager_input_streaming": True,
            }
            for t in sorted(tools, key=lambda t: t.name)
        ]

    def schema(self, name: str) -> dict | None:
        return next((d["input_schema"] for d in self.definitions if d["name"] == name), None)

    async def call(self, name: str, arguments: dict) -> ToolOutcome:
        start = time.perf_counter()
        queries = None
        try:
            result = await self._client.call_tool(name, arguments)
            text = "\n".join(c.text for c in result.content if getattr(c, "type", None) == "text")
            ok = not result.is_error
            count = (result.meta or {}).get(QUERY_COUNT_META)
            queries = count if isinstance(count, int) else None
            self.queries += queries or 0
        except Exception as exc:  # noqa: BLE001 - transport errors become tool errors the model can react to
            text, ok = f"Tool {name} failed: {exc}", False
        ms = int((time.perf_counter() - start) * 1000)
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        limit = self._settings.tool_result_chars
        if len(text) > limit:
            text = text[:limit] + f"\n[... truncated {len(text) - limit} characters; narrow the request]"
        return ToolOutcome(ok=ok, text=text, data=data, ms=ms, queries=queries)


def validate_arguments(arguments: Any, schema: dict | None) -> str | None:
    """Light structural check of streamed tool input. The MCP server validates fully."""
    if not isinstance(arguments, dict):
        return "Tool input must be a JSON object."
    if schema:
        missing = [k for k in schema.get("required", []) if k not in arguments]
        if missing:
            return f"Missing required argument(s): {', '.join(missing)}."
        unknown = [k for k in arguments if k not in schema.get("properties", {})]
        if unknown:
            return f"Unknown argument(s): {', '.join(unknown)}."
    return None


@contextlib.asynccontextmanager
async def open_toolbox(settings: Settings) -> AsyncIterator[Toolbox]:
    """Connect to the MCP server (HTTP), or run it in-process when RCNUM_MCP_URL is unset."""
    if settings.mcp_url:
        import httpx2
        from mcp.client.streamable_http import streamable_http_client

        headers = {"Authorization": f"Bearer {settings.mcp_api_key}"} if settings.mcp_api_key else {}
        async with (
            httpx2.AsyncClient(headers=headers, timeout=60) as http,
            Client(streamable_http_client(settings.mcp_url, http_client=http)) as session,
        ):
            box = Toolbox(session, settings)
            await box.load()
            yield box
    else:
        from rcnum_graphrag.mcp_server import server

        if server.state().endpoint != settings.sparql_endpoint:  # keep the warm lexicon between runs
            server.configure(settings.sparql_endpoint)
        async with Client(server.mcp) as session:
            box = Toolbox(session, settings)
            await box.load()
            yield box
