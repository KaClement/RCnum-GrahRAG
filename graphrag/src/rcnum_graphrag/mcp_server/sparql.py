"""Read-only SPARQL access: validation, safe term building, IRI compaction."""

from __future__ import annotations

import re
import time
import unicodedata
from contextvars import ContextVar
from datetime import date

import httpx
from opentelemetry import trace
from opentelemetry.trace import StatusCode

from .. import metrics
from ..telemetry import clip

tracer = trace.get_tracer("rcnum.mcp")

PREFIXES: dict[str, str] = {
    "rc": "http://purl.org/rcnum/onto/rc#",
    "doc": "http://purl.org/rcnum/doc/",
    "pers": "http://purl.org/rcnum/personne/",
    "pat": "http://purl.org/rcnum/patronyme/",
    "ensp": "http://purl.org/rcnum/enspers/",
    "topo": "http://unige.ch/rcnum/",
    "graph": "http://purl.org/rcnum/graph/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}
PROLOGUE = "".join(f"PREFIX {p}: <{ns}>\n" for p, ns in PREFIXES.items())

_IRI_FORBIDDEN = re.compile(r'[\x00-\x20<>"{}|\\^`]')
_PREFIX_DECL = re.compile(r"PREFIX\s+([A-Za-z][\w-]*)?\s*:", re.IGNORECASE)
_XSD_REGEX_SPECIAL = re.compile(r"([\\.^$|?*+()\[\]{}-])")
_ACCENT_CLASSES = {
    "a": "aàâäáã", "e": "eéèêë", "i": "iîïíìy", "o": "oôöóò", "u": "uùûüú",
    "c": "cç", "y": "yÿiï", "n": "nñ",
}  # fmt: skip


# Queries sent to the endpoint during the current tool call. A list (not an int) so that tasks
# spawned inside a tool, which copy the context, add to the same counter.
QUERY_COUNT: ContextVar[list[int] | None] = ContextVar("rcnum_query_count", default=None)


class QueryError(ValueError):
    """The query is invalid, not read-only, or the endpoint rejected it."""


# --- terms -------------------------------------------------------------------
def expand(term: str) -> str:
    """Prefixed name or full IRI -> full IRI (validated, safe to put in <...>)."""
    term = term.strip().strip("<>")
    if not term.startswith(("http://", "https://", "urn:")):
        prefix, sep, local = term.partition(":")
        if not sep or prefix not in PREFIXES:
            raise QueryError(f"Unknown prefix in {term!r}; known prefixes: {', '.join(PREFIXES)}")
        term = PREFIXES[prefix] + local
    if _IRI_FORBIDDEN.search(term):
        raise QueryError(f"Invalid IRI: {term!r}")
    return term


def compact(iri: str) -> str:
    """Full IRI -> prefixed name when a known prefix matches (saves tokens)."""
    for prefix, ns in sorted(PREFIXES.items(), key=lambda kv: -len(kv[1])):
        if iri.startswith(ns) and _IRI_FORBIDDEN.search(iri[len(ns) :]) is None:
            return f"{prefix}:{iri[len(ns) :]}"
    return iri


def sparql_string(text: str) -> str:
    """A Python string as a SPARQL string literal."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'"{escaped}"'


def fold(text: str) -> str:
    """Lower-case, accent-free, apostrophe-normalised form used for matching."""
    decomposed = unicodedata.normalize("NFKD", text.replace("’", "'"))
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def accent_insensitive_regex(term: str) -> str:
    """Regex (XPath flavour) matching `term` regardless of accents; use with the "i" flag.

    Spelling in the registers varies (é/e, i/y, ç/c); 'Geneve', 'Genève' and
    'Genefve' are not equivalent, but the first two at least match each other.
    """
    out = []
    for ch in fold(term):
        if ch in _ACCENT_CLASSES:
            out.append(f"[{_ACCENT_CLASSES[ch]}]")
        elif ch == "'":
            out.append("['’]")
        elif ch == " ":
            out.append(r"\s+")
        else:
            out.append(_XSD_REGEX_SPECIAL.sub(r"\\\1", ch))
    return "".join(out)


def iso_date(value: str | None, name: str) -> str | None:
    if value is None or value == "":
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise QueryError(f"{name} must be an ISO date (YYYY-MM-DD), got {value!r}") from exc


# --- validation ----------------------------------------------------------------
def with_prologue(query: str) -> str:
    """Prepend the standard PREFIX declarations the query does not declare itself."""
    declared = {m.group(1) or "" for m in _PREFIX_DECL.finditer(query)}
    missing = "".join(f"PREFIX {p}: <{ns}>\n" for p, ns in PREFIXES.items() if p not in declared)
    return missing + query


def validate_read_query(query: str) -> str:
    """Parse the query; return its form (SELECT/ASK/CONSTRUCT/DESCRIBE) or raise QueryError."""
    from pyparsing import ParseException
    from rdflib.plugins.sparql.parser import parseQuery

    try:
        parsed = parseQuery(query)
    except ParseException as exc:
        if re.search(r"\b(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|ADD|MOVE|COPY)\b", query, re.IGNORECASE):
            raise QueryError("Only read queries (SELECT, ASK, CONSTRUCT, DESCRIBE) are allowed.") from exc
        raise QueryError(f"SPARQL syntax error: {exc}") from exc
    return parsed[1].name.replace("Query", "").upper()


# --- client --------------------------------------------------------------------
class SparqlClient:
    def __init__(self, endpoint: str, timeout: float = 30.0) -> None:
        self.endpoint = endpoint
        self._http = httpx.AsyncClient(timeout=timeout, headers={"User-Agent": "rcnum-mcp"})

    async def _post(self, query: str, accept: str) -> httpx.Response:
        if (counter := QUERY_COUNT.get()) is not None:
            counter[0] += 1
        start = time.perf_counter()
        ok = False
        # A span only inside a traced request (a tool call): health checks and warm-up stay out of the traces.
        traced = trace.get_current_span().get_span_context().is_valid
        span = tracer.start_span("sparql", attributes={"db.system.name": "fuseki", "db.operation.name": "query",
                                                       "db.query.text": clip(query, 2000)}) if traced else None  # fmt: skip
        try:
            try:
                response = await self._http.post(self.endpoint, data={"query": query}, headers={"Accept": accept})
            except httpx.TimeoutException as exc:
                raise QueryError("The query timed out; add filters or a LIMIT.") from exc
            except httpx.HTTPError as exc:
                raise QueryError(f"Knowledge-graph endpoint unavailable: {exc}") from exc
            if response.status_code >= 400:
                raise QueryError(f"Endpoint error {response.status_code}: {response.text[:500]}")
            ok = True
            return response
        finally:
            seconds = time.perf_counter() - start
            metrics.SPARQL_QUERIES.labels(ok=str(ok).lower()).inc()
            metrics.SPARQL_SECONDS.observe(seconds)
            if span is not None:
                span.set_attribute("rcnum.duration_ms", int(seconds * 1000))
                if not ok:
                    span.set_status(StatusCode.ERROR)
                span.end()

    async def select(self, query: str) -> list[dict[str, dict]]:
        """Raw SPARQL JSON bindings."""
        response = await self._post(with_prologue(query), "application/sparql-results+json")
        return response.json()["results"]["bindings"]

    async def rows(self, query: str) -> list[dict[str, str]]:
        """Bindings as {variable: value} (full IRIs, plain literal values)."""
        return [{k: v["value"] for k, v in b.items()} for b in await self.select(query)]

    async def ask(self, query: str) -> bool:
        response = await self._post(with_prologue(query), "application/sparql-results+json")
        return bool(response.json()["boolean"])

    async def graph(self, query: str) -> str:
        response = await self._post(with_prologue(query), "text/turtle")
        return response.text

    async def aclose(self) -> None:
        await self._http.aclose()
