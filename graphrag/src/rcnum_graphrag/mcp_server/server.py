"""MCP server exposing the RCnum knowledge graph to GraphRAG agents.

Tools follow the GraphRAG loop: link entities -> retrieve candidates -> read and
expand -> (aggregate with raw SPARQL) -> answer with citations (objet IRI, date, folio).
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field

from .. import metrics
from ..telemetry import setup_tracing
from .annotations import parse_mentions
from .lexicon import KINDS, RELEASE_QUERY, Lexicon
from .schema import SCHEMA_GUIDE
from .sparql import (
    QUERY_COUNT,
    QueryError,
    SparqlClient,
    accent_insensitive_regex,
    compact,
    expand,
    fold,
    iso_date,
    sparql_string,
    validate_read_query,
)

log = logging.getLogger("rcnum.mcp")

VERSION_PRIORITY = ("3b", "unspecified", "4", "1")
MAX_LITERAL = 3000
PREFIXES_PAT = "http://purl.org/rcnum/patronyme/"
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = """\
Knowledge graph of the Registres du Conseil de Genève (Geneva council minutes, 1545-1550,
Middle French), plus an index of persons (1536-1544) and places.

Recommended GraphRAG workflow:
1. Link names from the question with `search_entities` (spellings vary a lot in the sources).
2. Retrieve candidate items with `search_registers` (keywords, dates), `get_sessions` (a day or
   a period) or `find_mentions` (items annotated with an entity; 1545 only).
3. Read the evidence with `get_objet`; expand with `describe_entity`.
4. For counts or structured questions, read `get_graph_schema` then use `sparql_query`.
Ground every statement in retrieved text and cite the objet IRI, the date and the folio.
"""


@dataclass
class State:
    endpoint: str
    client: SparqlClient = field(init=False)
    lexicon: Lexicon = field(init=False)
    stats: str | None = None

    def __post_init__(self) -> None:
        self.client = SparqlClient(self.endpoint, timeout=float(os.environ.get("RCNUM_QUERY_TIMEOUT", "30")))
        self.lexicon = Lexicon(self.client)


_state: State | None = None


def state() -> State:
    global _state
    if _state is None:
        _state = State(os.environ.get("RCNUM_SPARQL_ENDPOINT", "http://localhost:3030/rcnum/sparql"))
    return _state


def configure(endpoint: str) -> None:
    """Point the server at another endpoint (tests, scripts)."""
    global _state
    _state = State(endpoint)


# Key of the per-call SPARQL query count in a tool result's `_meta` (not shown to the model).
QUERY_COUNT_META = "rcnum/sparql_queries"


class CountingMCPServer(MCPServer):
    """Reports, in each tool result's `_meta`, how many SPARQL queries the call sent to the endpoint."""

    async def _handle_call_tool(self, ctx, params):  # type: ignore[override]
        counter = [0]
        token = QUERY_COUNT.set(counter)
        start = time.perf_counter()
        result = None
        try:
            result = await super()._handle_call_tool(ctx, params)
        finally:
            QUERY_COUNT.reset(token)
            ok = isinstance(result, CallToolResult) and not result.is_error
            # Tool names are bounded by the registered tools; unknown names share one label.
            tool = params.name if self._tool_manager.get_tool(params.name) else "unknown"
            metrics.MCP_TOOL_CALLS.labels(tool=tool, ok=str(ok).lower()).inc()
            metrics.MCP_TOOL_SECONDS.labels(tool=tool).observe(time.perf_counter() - start)
        if isinstance(result, CallToolResult):
            result = result.model_copy(update={"meta": {**(result.meta or {}), QUERY_COUNT_META: counter[0]}})
        return result


mcp = CountingMCPServer(name="rcnum-kg", title="RCnum knowledge graph", instructions=INSTRUCTIONS, version="0.1.0")


def cite_folio(folio: str | None) -> str | None:
    """Folio id -> human citation: '40_f98v°' -> 'RC 40, f. 98v°'."""
    if not folio:
        return None
    register, sep, page = folio.partition("_f")
    return f"RC {register}, f. {page}" if sep and register.isdigit() else folio


# --- helpers -----------------------------------------------------------------
def _iri(term: str) -> str:
    try:
        return expand(term)
    except QueryError as exc:
        raise ToolError(str(exc)) from exc


async def _rows(query: str) -> list[dict[str, str]]:
    try:
        return await state().client.rows(query)
    except QueryError as exc:
        raise ToolError(str(exc)) from exc


def _values(iris: list[str]) -> str:
    return " ".join(f"<{i}>" for i in iris)


def _best_version(versions: dict[str, str]) -> tuple[str | None, str | None]:
    for v in VERSION_PRIORITY:
        if v in versions:
            return v, versions[v]
    return next(iter(versions.items()), (None, None))


def _snippet(text: str, patterns: list[str], width: int = 160) -> str:
    import re

    starts = [m.start() for p in patterns if (m := re.search(p, text, re.IGNORECASE))]
    if not starts:
        return text[: 2 * width] + ("…" if len(text) > 2 * width else "")
    start = max(0, min(starts) - width)
    end = min(len(text), min(starts) + width)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


async def _headings(objets: list[str]) -> dict[str, str]:
    if not objets:
        return {}
    rows = await _rows(f"""
        SELECT ?objet ?v ?h WHERE {{
          VALUES ?objet {{ {_values(objets)} }}
          ?objet rc:lemme ?l . ?l rc:version ?v ; rc:contenu ?h .
        }}""")
    by_objet: dict[str, dict[str, str]] = {}
    for r in rows:
        by_objet.setdefault(r["objet"], {})[r["v"]] = r["h"]
    return {o: _best_version(v)[1] for o, v in by_objet.items()}


async def _labels(iris: list[str]) -> dict[str, str]:
    if not iris:
        return {}
    rows = await _rows(f"""
        SELECT ?s (SAMPLE(?l) AS ?label) WHERE {{ VALUES ?s {{ {_values(iris)} }} ?s rdfs:label ?l }}
        GROUP BY ?s""")
    return {r["s"]: r["label"] for r in rows}


def _cell(binding: dict) -> str:
    if binding["type"] == "uri":
        return compact(binding["value"])
    if binding["type"] == "bnode":
        return f"_:{binding['value']}"
    value = binding["value"]
    return value if len(value) <= MAX_LITERAL else value[:MAX_LITERAL] + "…[truncated]"


# --- tools ---------------------------------------------------------------------
@mcp.tool(annotations=READ_ONLY)
async def get_graph_schema() -> str:
    """Schema guide for writing SPARQL: classes, properties, text versions, IRI patterns,
    caveats and example queries, plus live entity counts. Read it before `sparql_query`."""
    st = state()
    if st.stats is None:
        rows = await _rows("""
            SELECT ?class (COUNT(?s) AS ?n) WHERE {
              VALUES ?class { rc:Registre rc:Seance rc:Partie rc:Objet rc:Personne rc:Patronyme
                              topo:Entite_Geographique }
              ?s a ?class } GROUP BY ?class ORDER BY DESC(?n)""")
        release = await _rows(RELEASE_QUERY)
        counts = "\n".join(f"- {compact(r['class'])}: {r['n']}" for r in rows)
        st.stats = f"\n## Live counts (release {release[0]['id'] if release else '?'})\n{counts}\n"
    return SCHEMA_GUIDE + st.stats


@mcp.tool(annotations=READ_ONLY)
async def search_entities(
    name: Annotated[str, Field(description="Name as written in the question, e.g. 'Guy Gindron', 'Corraterie'")],
    kinds: Annotated[
        list[Literal["person", "surname", "place"]] | None,
        Field(description="Restrict to these entity kinds (default: all)"),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=30)] = 10,
) -> dict:
    """Fuzzy entity linking (accent- and spelling-tolerant) against persons, surnames with
    their historical variants, and places with their historical toponyms. Returns IRIs to use
    with the other tools. Persons come from the 1536-1544 index; surnames are what the 1545
    NER annotations point to."""
    lex = state().lexicon
    try:
        await lex.ensure_loaded()
    except QueryError as exc:
        raise ToolError(str(exc)) from exc
    hits = lex.search(name, tuple(kinds) if kinds else KINDS, limit=limit)
    persons = [h["iri"] for h in hits if h["kind"] == "person"]
    details: dict[str, list[str]] = {}
    if persons:
        for r in await _rows(f"SELECT ?p ?q WHERE {{ VALUES ?p {{ {_values(persons)} }} ?p rc:qualite ?q }}"):
            details.setdefault(r["p"], []).append(r["q"])
    for h in hits:
        if h["iri"] in details:
            h["qualites"] = details[h["iri"]][:4]
        h["iri"] = compact(h["iri"])
    return {"query": name, "matches": hits}


@mcp.tool(annotations=READ_ONLY)
async def search_registers(
    keywords: Annotated[
        list[str], Field(min_length=1, max_length=5, description="All must occur (AND), accent-insensitive")
    ],
    date_from: Annotated[str | None, Field(description="ISO date, inclusive")] = None,
    date_to: Annotated[str | None, Field(description="ISO date, inclusive")] = None,
    version: Annotated[
        Literal["any", "1", "3b", "4", "unspecified"], Field(description="Text version to search (default any)")
    ] = "any",
    limit: Annotated[int, Field(ge=1, le=30)] = 10,
) -> dict:
    """Keyword search over the headings and bodies of council items (objets), optionally within
    a date range. Returns objet IRIs with date, folio, heading and a snippet; read the full
    text with `get_objet`. Tip: 1545 has modernised spelling (version 3b); 1546-1550 only
    original spelling, so also try old forms (e.g. 'Genefve', 'chasteau' / 'chastel')."""
    try:
        start, end = iso_date(date_from, "date_from"), iso_date(date_to, "date_to")
    except QueryError as exc:
        raise ToolError(str(exc)) from exc
    patterns = [accent_insensitive_regex(k) for k in keywords if k.strip()]
    if not patterns:
        raise ToolError("Give at least one non-empty keyword.")
    filters = " && ".join(f'REGEX(?text, {sparql_string(p)}, "i")' for p in patterns)
    date_filter = ""
    if start or end:
        conds = ["BOUND(?date)"]
        conds += [f'?date >= "{start}"^^xsd:date'] if start else []
        conds += [f'?date <= "{end}"^^xsd:date'] if end else []
        date_filter = f"FILTER({' && '.join(conds)})"
    version_filter = f"FILTER(?version = {sparql_string(version)})" if version != "any" else ""
    rows = await _rows(f"""
        SELECT ?objet ?field ?version ?text ?date ?seance ?folio WHERE {{
          ?objet a rc:Objet .
          {{ ?objet rc:texte ?t BIND("texte" AS ?field) }} UNION {{ ?objet rc:lemme ?t BIND("lemme" AS ?field) }}
          ?t rc:version ?version ; rc:contenu ?text .
          {version_filter}
          FILTER({filters})
          OPTIONAL {{ ?seance rc:objet ?objet ; a rc:Seance . OPTIONAL {{ ?seance rc:date ?date }} }}
          OPTIONAL {{ ?objet rc:folio_debut ?folio }}
          {date_filter}
        }} ORDER BY ?date ?objet LIMIT {limit * 8 + 1}""")

    grouped: dict[str, dict] = {}
    for r in rows:
        g = grouped.setdefault(r["objet"], {"row": r, "texts": {}, "versions": set()})
        g["versions"].add(r["version"])
        if r["field"] == "texte" or r["version"] not in g["texts"]:
            g["texts"][r["version"]] = r["text"]
    objets = list(grouped)[:limit]
    headings = await _headings(objets)
    results = []
    for o in objets:
        g = grouped[o]
        version_used, text = _best_version(g["texts"])
        results.append(
            {
                "objet": compact(o),
                "date": g["row"].get("date"),
                "seance": compact(g["row"]["seance"]) if "seance" in g["row"] else None,
                "folio": g["row"].get("folio"),
                "heading": headings.get(o),
                "snippet": _snippet(text or "", patterns),
                "snippet_version": version_used,
                "matched_versions": sorted(g["versions"]),
            }
        )
    return {"keywords": keywords, "results": results, "more_available": len(grouped) > limit or len(rows) > limit * 8}


@mcp.tool(annotations=READ_ONLY)
async def get_sessions(
    date_from: Annotated[str, Field(description="ISO date, inclusive")],
    date_to: Annotated[str | None, Field(description="ISO date, inclusive (default: same day)")] = None,
    limit: Annotated[int, Field(ge=1, le=20, description="Max sittings")] = 5,
) -> dict:
    """Council sittings in a date range with the headings of all their items, in agenda order.
    Use it for 'what happened on <date>' questions, then `get_objet` for full texts."""
    try:
        start = iso_date(date_from, "date_from")
        end = iso_date(date_to, "date_to") or start
    except QueryError as exc:
        raise ToolError(str(exc)) from exc
    seances = await _rows(f"""
        SELECT ?seance ?date (SAMPLE(?f) AS ?folio) WHERE {{
          ?seance a rc:Seance ; rc:date ?date .
          FILTER(?date >= "{start}"^^xsd:date && ?date <= "{end}"^^xsd:date)
          OPTIONAL {{ ?seance rc:folio_debut ?f }}
        }} GROUP BY ?seance ?date ORDER BY ?date ?seance LIMIT {limit + 1}""")
    shown = seances[:limit]
    items: dict[str, list] = {s["seance"]: [] for s in shown}
    if shown:
        rows = await _rows(f"""
            SELECT ?seance ?objet ?seqno WHERE {{
              VALUES ?seance {{ {_values(list(items))} }}
              ?seance rc:objet ?objet . OPTIONAL {{ ?objet rc:seqno ?seqno }}
            }}""")
        headings = await _headings([r["objet"] for r in rows])
        for r in sorted(rows, key=lambda r: int(r.get("seqno", 0))):
            items[r["seance"]].append({"objet": compact(r["objet"]), "heading": headings.get(r["objet"])})
    return {
        "sessions": [
            {"seance": compact(s["seance"]), "date": s["date"], "folio": s.get("folio"), "items": items[s["seance"]]}
            for s in shown
        ],
        "more_available": len(seances) > limit,
    }


@mcp.tool(annotations=READ_ONLY)
async def get_objet(
    objet: Annotated[str, Field(description="Objet IRI, e.g. 'doc:O-39-001-01'")],
    versions: Annotated[
        list[Literal["1", "3b", "4", "unspecified"]] | None,
        Field(description="Text versions to return (default: all available)"),
    ] = None,
    min_confidence: Annotated[float, Field(ge=0, le=1, description="Threshold for NER mentions")] = 0.8,
) -> dict:
    """Full record of one council item: sitting date, folio, heading and body text in every
    available version, attendees of its section, and named-entity mentions (1545) with the
    surname/place IRIs they link to. This is the evidence to quote and cite."""
    iri = _iri(objet)
    context = await _rows(f"""
        SELECT ?label ?folio ?seqno ?seance ?date ?partie WHERE {{
          <{iri}> a rc:Objet .
          OPTIONAL {{ <{iri}> rdfs:label ?label }} OPTIONAL {{ <{iri}> rc:folio_debut ?folio }}
          OPTIONAL {{ <{iri}> rc:seqno ?seqno }}
          OPTIONAL {{ ?seance rc:objet <{iri}> ; a rc:Seance . OPTIONAL {{ ?seance rc:date ?date }} }}
          OPTIONAL {{ ?partie rc:objet <{iri}> ; a rc:Partie }}
        }} LIMIT 1""")
    if not context:
        raise ToolError(f"{objet} is not an rc:Objet; use describe_entity for other resources.")
    ctx = context[0]
    texts = await _rows(f"""
        SELECT ?field ?v ?c ?tag WHERE {{
          {{ <{iri}> rc:texte ?n BIND("texte" AS ?field) }} UNION {{ <{iri}> rc:lemme ?n BIND("heading" AS ?field) }}
          ?n rc:version ?v ; rc:contenu ?c . OPTIONAL {{ ?n rc:contenu_tag ?tag }}
        }}""")
    record: dict[str, dict[str, str]] = {"heading": {}, "texte": {}}
    mentions = []
    for t in texts:
        if versions and t["v"] not in versions:
            continue
        record[t["field"]][t["v"]] = t["c"]
        if "tag" in t:
            mentions += [m for m in parse_mentions(t["tag"]) if (m.confidence or 0) >= min_confidence]
    unique = {(m.ref, m.surface): m for m in mentions}
    ref_labels = await _labels(sorted({m.ref for m in unique.values()}))

    attendees: list[str] = []
    if "partie" in ctx:
        rows = await _rows(f"""
            SELECT DISTINCT ?name WHERE {{
              <{ctx["partie"]}> rc:nom_participant ?n . ?n rc:contenu ?name ; rc:version ?v .
              FILTER(?v IN ("3b", "unspecified")) }}""")
        attendees = sorted(r["name"] for r in rows)
    return {
        "objet": compact(iri),
        "date": ctx.get("date"),
        "seance": compact(ctx["seance"]) if "seance" in ctx else None,
        "partie": compact(ctx["partie"]) if "partie" in ctx else None,
        "folio": ctx.get("folio"),
        "cite_as": cite_folio(ctx.get("folio")),
        "seqno": int(ctx["seqno"]) if "seqno" in ctx else None,
        "heading": record["heading"],
        "text": record["texte"],
        "attendees": attendees,
        "mentions": [
            {
                "surface": m.surface,
                "type": m.type,
                "ref": compact(m.ref),
                "ref_label": ref_labels.get(m.ref),
                "confidence": m.confidence,
            }
            for m in unique.values()
        ],
        "note": "Versions: 1 = raw transcription, 3b = modernised, 4 = modern summary, unspecified = 1546-1550.",
    }


async def _annotated_items(refs: list[str], min_confidence: float) -> dict[str, dict]:
    """Objets whose NER annotations point to one of `refs` (full IRIs), in date order."""
    contains = " || ".join(f"CONTAINS(?tag, {sparql_string(f'ref={chr(34)}{r}{chr(34)}')})" for r in refs)
    rows = await _rows(f"""
        SELECT ?objet ?tag ?date ?folio WHERE {{
          ?t rc:contenu_tag ?tag . FILTER({contains})
          ?objet rc:texte|rc:lemme ?t . ?objet a rc:Objet .
          OPTIONAL {{ ?s rc:objet ?objet ; a rc:Seance ; rc:date ?date }}
          OPTIONAL {{ ?objet rc:folio_debut ?folio }}
        }} ORDER BY ?date ?objet""")
    by_objet: dict[str, dict] = {}
    for r in rows:
        hits = [m for m in parse_mentions(r["tag"]) if m.ref in refs and (m.confidence or 0) >= min_confidence]
        if not hits:
            continue
        entry = by_objet.setdefault(
            r["objet"], {"date": r.get("date"), "folio": r.get("folio"), "surfaces": set(), "confidence": 0.0}
        )
        entry["surfaces"].update(m.surface for m in hits)
        entry["confidence"] = max(entry["confidence"], *(m.confidence or 0 for m in hits))
    return by_objet


@mcp.tool(annotations=READ_ONLY)
async def find_mentions(
    entity: Annotated[str, Field(description="Surname (pat:…), person (pers:…) or place (topo:…) IRI")],
    min_confidence: Annotated[float, Field(ge=0, le=1)] = 0.8,
    limit: Annotated[int, Field(ge=1, le=50)] = 20,
) -> dict:
    """Council items whose named-entity annotations point to this entity (1545 register only).
    A person IRI also matches its surname, since most annotations are surname-level: check
    the text to confirm which individual is meant. For 1546-1550 use `search_registers` with the
    entity's spelling variants (returned here as `search_forms`)."""
    iri = _iri(entity)
    refs = [iri]
    resolved_from = None
    surname = await _rows(f"SELECT ?pat WHERE {{ ?pat rc:individu <{iri}> }}")
    if surname:
        refs, resolved_from = [iri, *(r["pat"] for r in surname)], compact(iri)
    forms = await _rows(f"""
        SELECT DISTINCT ?form WHERE {{ VALUES ?e {{ {_values(refs)} }}
          ?e rdfs:label|rc:variante|topo:nom_actuel|topo:rc_toponyme ?form }}""")
    by_objet = await _annotated_items(refs, min_confidence)
    objets = list(by_objet)[:limit]
    headings = await _headings(objets)
    return {
        "entity": compact(iri),
        "resolved_to_surnames": [compact(r) for r in refs[1:]] if resolved_from else None,
        "search_forms": sorted(r["form"] for r in forms)[:20],
        "items": [
            {
                "objet": compact(o),
                "date": by_objet[o]["date"],
                "folio": by_objet[o]["folio"],
                "heading": headings.get(o),
                "surfaces": sorted(by_objet[o]["surfaces"]),
                "confidence": by_objet[o]["confidence"],
            }
            for o in objets
        ],
        "total_items": len(by_objet),
    }


@mcp.tool(annotations=READ_ONLY)
async def find_persons_in_text(
    text: Annotated[str, Field(max_length=2000, description="Free text, e.g. the user's question")],
) -> dict:
    """Persons of the index named in a text (precision first: full names, exact or a close
    spelling variant). A surname given alone is returned under `surnames`, with how many
    indexed individuals carry it. Use `search_entities` for a single name you already isolated."""
    lex = state().lexicon
    try:
        await lex.ensure_loaded()
    except QueryError as exc:
        raise ToolError(str(exc)) from exc
    found = lex.persons_in_text(text)
    surnames = found["surnames"]
    if surnames:
        counts = await _rows(f"""
            SELECT ?pat (COUNT(?p) AS ?n) WHERE {{ VALUES ?pat {{ {_values([x["iri"] for x in surnames])} }}
              OPTIONAL {{ ?pat rc:individu ?p }} }} GROUP BY ?pat""")
        by_iri = {r["pat"]: int(r["n"]) for r in counts}
        for x in surnames:
            x["individuals"] = by_iri.get(x["iri"], 0)
    for x in found["persons"] + surnames:
        x["iri"] = compact(x["iri"])
    return found


GRAPH_NODE_CLASSES = {
    "http://purl.org/rcnum/onto/rc#Personne": "person",
    "http://purl.org/rcnum/onto/rc#Ensemble_de_Personnes": "group",
    "http://purl.org/rcnum/onto/rc#Patronyme": "surname",
}
MAX_SURNAME_INDIVIDUALS = 5


def _relation_type(predicate: str) -> tuple[str, bool]:
    """rc:AMBIGU__son_mari -> ('SON_MARI', ambiguous=True), Neo4j-style relationship type."""
    local = predicate.rsplit("#", 1)[-1]
    ambiguous = local.startswith("AMBIGU__")
    local = local.removeprefix("AMBIGU__")
    return local.replace(" ", "_").strip("_").upper(), ambiguous


def _display_name(label: str) -> str:
    """'GINDRON, Guy' -> 'Guy GINDRON' (node captions)."""
    surname, sep, given = label.partition(",")
    return f"{given.strip()} {surname.strip()}" if sep and given.strip() else label


@mcp.tool(annotations=READ_ONLY)
async def get_person_graph(
    entities: Annotated[
        list[str],
        Field(min_length=1, max_length=3, description="Person (pers:…) or surname (pat:…) IRIs to centre on"),
    ],
    max_mentions: Annotated[int, Field(ge=0, le=20, description="Objets annotated with each person")] = 6,
    max_neighbours: Annotated[int, Field(ge=1, le=60)] = 30,
    prefer_objets: Annotated[
        list[str] | None, Field(max_length=20, description="Objets to show first when they mention the person")
    ] = None,
) -> dict:
    """Subgraph around persons, for display or for relationship questions: kinship and other
    personal links (wife, son, guardian, servant… prefixed 'ambiguous' when the index is
    unsure), surnames, groups of persons, links among those neighbours, and the 1545 objets whose
    annotations name the person directly. A surname expands to its individuals when there are
    at most five. Returns nodes and edges."""
    preferred = {_iri(o) for o in prefer_objets or []}
    centres: list[str] = []
    surname_centres: list[str] = []
    for e in entities:
        iri = _iri(e)
        if iri.startswith(PREFIXES_PAT):
            surname_centres.append(iri)
        else:
            centres.append(iri)
    if surname_centres:
        rows = await _rows(
            f"SELECT ?pat ?p WHERE {{ VALUES ?pat {{ {_values(surname_centres)} }} ?pat rc:individu ?p }}"
        )
        by_pat: dict[str, list[str]] = {}
        for r in rows:
            by_pat.setdefault(r["pat"], []).append(r["p"])
        for people in by_pat.values():
            if len(people) <= MAX_SURNAME_INDIVIDUALS:
                centres += [p for p in sorted(people) if p not in centres]
    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str, str], dict] = {}

    def add_edge(source: str, target: str, predicate: str) -> None:
        rel, ambiguous = _relation_type(predicate)
        if rel == "INDIVIDU":  # surname -> person, shown as person -[NOM]-> surname
            source, target, rel = target, source, "NOM"
        edges.setdefault((source, target, rel), {"source": compact(source), "target": compact(target),
                                                 "type": rel, "ambiguous": ambiguous})  # fmt: skip

    if centres:
        rows = await _rows(f"""
            SELECT ?c ?p ?n ?k ?dir WHERE {{
              VALUES ?c {{ {_values(centres)} }}
              {{ ?c ?p ?n . BIND("out" AS ?dir) }} UNION {{ ?n ?p ?c . BIND("in" AS ?dir) }}
              ?n a ?k . FILTER(?k IN (rc:Personne, rc:Ensemble_de_Personnes, rc:Patronyme))
              FILTER(STRSTARTS(STR(?p), "http://purl.org/rcnum/onto/rc#"))
            }}""")
        per_centre: dict[str, int] = {}
        for r in rows:
            if r["n"] not in nodes and r["n"] not in centres:
                if per_centre.get(r["c"], 0) >= max_neighbours:
                    continue
                per_centre[r["c"]] = per_centre.get(r["c"], 0) + 1
            nodes.setdefault(r["n"], {"kind": GRAPH_NODE_CLASSES[r["k"]]})
            if r["dir"] == "out":
                add_edge(r["c"], r["n"], r["p"])
            else:
                add_edge(r["n"], r["c"], r["p"])
    for c in centres:
        nodes[c] = {"kind": "person", "centre": True}
    for s in surname_centres:
        nodes.setdefault(s, {"kind": "surname"})["centre"] = True

    people = [i for i, n in nodes.items() if n["kind"] == "person"]
    if len(people) > 1:  # links among the neighbours (family structure)
        for r in await _rows(f"""
            SELECT ?a ?p ?b WHERE {{ VALUES ?a {{ {_values(people)} }} VALUES ?b {{ {_values(people)} }}
              ?a ?p ?b . FILTER(STRSTARTS(STR(?p), "http://purl.org/rcnum/onto/rc#")) }}"""):
            add_edge(r["a"], r["b"], r["p"])
    labels = await _labels(list(nodes))
    props: dict[str, dict[str, list[str]]] = {}
    if people:
        for r in await _rows(f"""
            SELECT ?p ?k ?v WHERE {{ VALUES ?p {{ {_values(people)} }}
              {{ ?p rc:qualite ?v . BIND("qualites" AS ?k) }} UNION {{ ?p rc:prenom ?v . BIND("prenom" AS ?k) }} }}"""):
            props.setdefault(r["p"], {}).setdefault(r["k"], []).append(r["v"])

    if max_mentions and centres:
        for c in centres:
            # (objet, info, annotated entity): direct person annotations first; then surname-level ones,
            # attached to the person only when the annotated text also gives the first name, else to the surname.
            chosen: dict[str, tuple[dict, str]] = {o: (i, c) for o, i in (await _annotated_items([c], 0.8)).items()}
            if len(chosen) < max_mentions:
                given = [fold(g) for g in props.get(c, {}).get("prenom", [])]
                for pat in [r["pat"] for r in await _rows(f"SELECT ?pat WHERE {{ ?pat rc:individu <{c}> }}")]:
                    for objet, info in (await _annotated_items([pat], 0.8)).items():
                        named = any(g and g in fold(x) for g in given for x in info["surfaces"])
                        chosen.setdefault(objet, (info, c if named else pat))
            ranked = sorted(chosen.items(), key=lambda kv: (kv[0] not in preferred, kv[1][1] != c,
                                                            -kv[1][0]["confidence"], kv[1][0]["date"] or ""))  # fmt: skip
            ranked = ranked[:max_mentions]
            headings = await _headings([o for o, _ in ranked])
            for objet, (info, target) in ranked:
                nodes.setdefault(objet, {"kind": "objet", "properties": {
                    "date": info["date"], "folio": info["folio"], "cite_as": cite_folio(info["folio"]),
                    "heading": headings.get(objet), "texte": ", ".join(sorted(info["surfaces"]))}})  # fmt: skip
                labels[objet] = cite_folio(info["folio"]) or compact(objet)
                if target not in nodes:
                    nodes[target] = {"kind": "surname"}
                    labels.update(await _labels([target]))
                edges.setdefault((objet, target, "MENTIONNE"), {
                    "source": compact(objet), "target": compact(target), "type": "MENTIONNE", "ambiguous": False,
                    "confidence": info["confidence"]})  # fmt: skip

    out_nodes = []
    for iri, n in nodes.items():
        label = labels.get(iri, compact(iri))
        properties = n.get("properties") or {}
        if n["kind"] == "person":
            properties = {"nom": label, **{k: sorted(v) for k, v in props.get(iri, {}).items()}}
            label = _display_name(label)
        elif n["kind"] == "group":
            label = label.split(",")[-1].strip().replace("_", " ") or label
        out_nodes.append({"id": compact(iri), "label": label, "kind": n["kind"], "centre": bool(n.get("centre")),
                          "properties": properties})  # fmt: skip
    return {"nodes": out_nodes, "edges": list(edges.values())}


@mcp.tool(annotations=READ_ONLY)
async def describe_entity(
    iri: Annotated[str, Field(description="Any IRI or prefixed name, e.g. 'pers:1071', 'doc:S-39-1'")],
    max_triples: Annotated[int, Field(ge=1, le=200)] = 60,
) -> dict:
    """One-hop neighbourhood of a resource: outgoing and incoming links with the labels of
    linked resources, versioned texts inlined, and the named graphs (sources) describing it.
    Use it to walk the graph (e.g. person -> kinship, sitting -> parts -> items)."""
    target = _iri(iri)
    out = await _rows(f"""
        SELECT ?p ?o (SAMPLE(?ol) AS ?label) (SAMPLE(?oc) AS ?text) (SAMPLE(?ov) AS ?version) WHERE {{
          <{target}> ?p ?o .
          OPTIONAL {{ ?o rdfs:label ?ol }} OPTIONAL {{ ?o rc:contenu ?oc ; rc:version ?ov }}
        }} GROUP BY ?p ?o ORDER BY ?p LIMIT {max_triples + 1}""")
    inc = await _rows(f"""
        SELECT ?s ?p (SAMPLE(?sl) AS ?label) WHERE {{
          ?s ?p <{target}> . OPTIONAL {{ ?s rdfs:label ?sl }}
        }} GROUP BY ?s ?p ORDER BY ?p LIMIT {max_triples + 1}""")
    graphs = await _rows(
        f"SELECT DISTINCT ?g WHERE {{ GRAPH ?g {{ {{ <{target}> ?p ?o }} UNION {{ ?s ?p <{target}> }} }} }}"
    )
    if not out and not inc:
        raise ToolError(f"No triples about {iri}. Use search_entities to find valid IRIs.")

    def trim(text: str) -> str:
        return text if len(text) <= 500 else text[:500] + "…"

    outgoing = []
    for r in out[:max_triples]:
        o = r["o"]
        is_iri = o.startswith(("http://", "https://"))
        item = {"p": compact(r["p"]), "o": compact(o) if is_iri else trim(o)}
        if "label" in r:
            item["label"] = r["label"]
        if "text" in r:
            item["text"] = trim(r["text"])
            item["version"] = r.get("version")
        outgoing.append(item)
    incoming = [
        {"s": compact(r["s"]), "p": compact(r["p"]), **({"label": r["label"]} if "label" in r else {})}
        for r in inc[:max_triples]
    ]
    return {
        "iri": compact(target),
        "graphs": [compact(g["g"]) for g in graphs],
        "outgoing": outgoing,
        "incoming": incoming,
        "truncated": len(out) > max_triples or len(inc) > max_triples,
    }


@mcp.tool(annotations=READ_ONLY)
async def sparql_query(
    query: Annotated[str, Field(description="SPARQL 1.1 SELECT/ASK/CONSTRUCT/DESCRIBE; standard prefixes predeclared")],
    max_rows: Annotated[int, Field(ge=1, le=500)] = 100,
) -> dict:
    """Run a read-only SPARQL query (for aggregations, comparisons, anything the other tools do
    not cover). Read `get_graph_schema` first. Updates are rejected; queries time out after 30 s;
    long literals are truncated. Always add a LIMIT."""
    try:
        form = validate_read_query(query)
        client = state().client
        if form == "ASK":
            return {"form": form, "boolean": await client.ask(query)}
        if form in ("CONSTRUCT", "DESCRIBE"):
            text = await client.graph(query)
            return {"form": form, "turtle": text[:20000], "truncated": len(text) > 20000}
        bindings = await client.select(query)
    except QueryError as exc:
        raise ToolError(str(exc)) from exc
    columns = sorted({k for b in bindings for k in b}, key=lambda k: query.find("?" + k) % 10**6)
    rows = [{k: _cell(v) for k, v in b.items()} for b in bindings[:max_rows]]
    return {
        "form": form,
        "columns": columns,
        "rows": rows,
        "row_count": len(bindings),
        "truncated": len(bindings) > max_rows,
    }


# --- resources -----------------------------------------------------------------
@mcp.resource("rcnum://schema", name="schema", mime_type="text/markdown",
              description="Schema guide for SPARQL over the RCnum graph")  # fmt: skip
async def schema_resource() -> str:
    return await get_graph_schema()


@mcp.resource("rcnum://release", name="release", mime_type="application/json",
              description="Provenance of the served knowledge-graph release")  # fmt: skip
async def release_resource() -> str:
    rows = await _rows("""
        SELECT ?graph ?id ?source ?license ?triples WHERE { GRAPH graph:meta {
          ?graph <http://purl.org/dc/terms/identifier> ?id ; <http://rdfs.org/ns/void#triples> ?triples .
          OPTIONAL { ?graph <http://purl.org/dc/terms/source> ?source }
          OPTIONAL { ?graph <http://purl.org/dc/terms/license> ?license } } } ORDER BY ?graph""")
    release = await _rows(RELEASE_QUERY)
    return json.dumps({"release": release[0]["id"] if release else None, "graphs": rows}, ensure_ascii=False, indent=1)


# --- HTTP app ------------------------------------------------------------------
@mcp.custom_route("/health", methods=["GET"])
async def health(request):
    from starlette.responses import JSONResponse

    try:
        ok = await state().client.ask("ASK {}")
    except QueryError as exc:
        return JSONResponse({"status": "degraded", "kg": str(exc)}, status_code=503)
    return JSONResponse({"status": "ok" if ok else "degraded", "endpoint": state().endpoint})


@mcp.custom_route("/metrics", methods=["GET"])
async def prometheus_metrics(request):
    from starlette.responses import Response

    body = metrics.exposition()
    if body is None:
        return Response("Prometheus support is not installed (observability extra).\n", status_code=404)
    return Response(body[0], media_type=body[1])


class BearerAuth:
    """Minimal ASGI guard: requires `Authorization: Bearer <key>` except on /health and /metrics."""

    def __init__(self, app, key: str, exempt: tuple[str, ...] = ("/health", "/metrics")) -> None:
        self.app, self.key, self.exempt = app, f"Bearer {key}", exempt

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] not in self.exempt:
            given = dict(scope["headers"]).get(b"authorization", b"").decode()
            if not hmac.compare_digest(given, self.key):
                body = b'{"error":"unauthorized"}'
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})  # fmt: skip
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def http_app(host: str = "0.0.0.0"):
    from mcp.server.transport_security import TransportSecuritySettings

    allowed = [h.strip() for h in os.environ.get("RCNUM_MCP_ALLOWED_HOSTS", "localhost:*,127.0.0.1:*,mcp:*").split(",")]
    app = mcp.streamable_http_app(
        stateless_http=True,  # no sticky sessions: scale horizontally behind a load balancer
        json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=allowed, allowed_origins=[]),
        host=host,
    )
    key = os.environ.get("RCNUM_MCP_API_KEY")
    return BearerAuth(app, key) if key else app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="rcnum-mcp", description="MCP server for the RCnum knowledge graph")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default=os.environ.get("RCNUM_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("RCNUM_MCP_PORT", "8000")))
    args = parser.parse_args(argv)
    logging.basicConfig(level=os.environ.get("RCNUM_LOG_LEVEL", "INFO"))
    if args.transport == "stdio":
        mcp.run("stdio")
        return
    import uvicorn

    if not os.environ.get("RCNUM_MCP_API_KEY"):
        log.warning("RCNUM_MCP_API_KEY not set: the MCP endpoint is unauthenticated")
    setup_tracing("rcnum-mcp")  # the SDK's server spans join the agent's traces (W3C context in `_meta`)
    uvicorn.run(http_app(args.host), host=args.host, port=args.port, log_level="info", proxy_headers=True)


if __name__ == "__main__":
    main()
