"""Per-source normalisation: from a raw landing file to a clean named graph.

Steps, in order:
  1. parse                       (syntax errors abort the build)
  2. repair invalid IRIs         (percent-encode characters forbidden by RFC 3987)
  3. clean literals              (Unicode NFC, strip BOM/zero-width, trim, drop empty
                                  and null markers such as "N/A")
  4. rewrite literals            (targeted regex fixes declared in the manifest)
  5. type dates                  ("1545-1-4" -> "1545-01-04"^^xsd:date)
  6. upgrade flat text           (rc:texte "..." -> rc:texte [rc:contenu ...; rc:version ...])
  7. prune empty text nodes      (a versioned text whose content was empty)
  8. canonicalise blank nodes    (stable IRIs for instances, stable labels for ontologies)
  9. filter predicates           (annotation layers keep only their own triples)

Every step is deterministic: the same input always yields the same triples.
"""

from __future__ import annotations

import hashlib
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, XSD

from .manifest import LiteralRewrite, Manifest, Source

RC = Namespace("http://purl.org/rcnum/onto/rc#")
GENID = "http://purl.org/rcnum/.well-known/genid/"

# Characters that may not appear in an IRI (RFC 3987): controls, space, <>"{}|\^`
_INVALID_IRI_CHARS = re.compile(r'[\x00-\x20<>"{}|\\^`\x7f]')
# Characters allowed verbatim in a generated IRI path segment
_UNSAFE_SEGMENT_CHARS = re.compile(r"[^A-Za-z0-9._~-]")
_INVISIBLE = dict.fromkeys(map(ord, "﻿\u200b‌‍⁠"), None)
_DATE = re.compile(r"^\s*(\d{1,4})-(\d{1,2})-(\d{1,2})\s*$")
_STRING_TYPES = {None, XSD.string, RDF.langString}
MAX_EXAMPLES = 5


@dataclass
class Stats:
    """Counters and a few examples for every normalisation action."""

    counts: Counter = field(default_factory=Counter)
    examples: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    def add(self, key: str, n: int = 1, example: str | None = None) -> None:
        self.counts[key] += n
        if example is not None and len(self.examples[key]) < MAX_EXAMPLES:
            self.examples[key].append(example)

    def as_dict(self) -> dict:
        return {k: {"count": v, "examples": self.examples.get(k, [])} for k, v in sorted(self.counts.items())}


# ---------------------------------------------------------------------------
# Individual steps (pure functions over a Graph, unit-tested in tests/)
# ---------------------------------------------------------------------------
def percent_encode(chars: str) -> str:
    return "".join(f"%{b:02X}" for b in chars.encode("utf-8"))


def repair_iri(term: URIRef) -> URIRef:
    text = str(term)
    if _INVALID_IRI_CHARS.search(text):
        return URIRef(_INVALID_IRI_CHARS.sub(lambda m: percent_encode(m.group()), text))
    return term


def repair_iris(g: Graph, stats: Stats) -> Graph:
    out = Graph()
    for triple in g:
        fixed = tuple(repair_iri(t) if isinstance(t, URIRef) else t for t in triple)
        for before, after in zip(triple, fixed):
            if before is not after and before != after:
                stats.add("iri_repaired", example=f"<{before}> -> <{after}>")
        out.add(fixed)
    return out


def clean_literal(lit: Literal, preserve_whitespace: bool) -> Literal | None:
    """Return the cleaned literal, or None if nothing meaningful is left."""
    if lit.datatype not in _STRING_TYPES:
        return lit
    text = unicodedata.normalize("NFC", str(lit)).translate(_INVISIBLE)
    if not preserve_whitespace:
        text = text.strip()
    if not text.strip():
        return None
    if text == str(lit):
        return lit
    return Literal(text, lang=lit.language, datatype=lit.datatype if lit.datatype != RDF.langString else None)


def clean_literals(g: Graph, preserve: frozenset[URIRef], null_markers: frozenset[str], stats: Stats) -> None:
    for s, p, o in list(g):
        if not isinstance(o, Literal):
            continue
        if getattr(o, "ill_typed", False):
            stats.add("ill_typed_literal", example=f"<{s}> <{p}> {o.n3()}")
        if str(o).strip() in null_markers:
            g.remove((s, p, o))
            stats.add("null_marker_dropped", example=f"<{s}> <{p}> {o.n3()}")
            continue
        cleaned = clean_literal(o, p in preserve)
        if cleaned is o:
            continue
        g.remove((s, p, o))
        if cleaned is None:
            stats.add("empty_literal_dropped", example=f"<{s}> <{p}> {o.n3()}")
        else:
            g.add((s, p, cleaned))
            stats.add("literal_cleaned", example=f"{o.n3()[:60]} -> {cleaned.n3()[:60]}")


def rewrite_literals(g: Graph, rewrites: tuple[LiteralRewrite, ...], stats: Stats) -> None:
    for rule in rewrites:
        for s, o in list(g.subject_objects(rule.predicate)):
            if not isinstance(o, Literal):
                continue
            new = rule.pattern.sub(rule.replace, str(o))
            if new != str(o):
                g.remove((s, rule.predicate, o))
                g.add((s, rule.predicate, Literal(new, lang=o.language, datatype=o.datatype)))
                stats.add("literal_rewritten", example=f"{o.n3()} -> {new!r}")


def parse_date(value: str) -> str | None:
    m = _DATE.match(value)
    if not m:
        return None
    y, mo, d = (int(x) for x in m.groups())
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def type_dates(g: Graph, predicates: frozenset[URIRef], stats: Stats) -> None:
    for p in predicates:
        for s, o in list(g.subject_objects(p)):
            if not isinstance(o, Literal):
                continue
            iso = parse_date(str(o))
            if iso is None:
                stats.add("invalid_date", example=f"<{s}> {o.n3()}")
                continue
            typed = Literal(iso, datatype=XSD.date)
            if typed != o:
                g.remove((s, p, o))
                g.add((s, p, typed))
                stats.add("date_typed")


def upgrade_flat_text(g: Graph, predicates: tuple[URIRef, ...], version: str, language: str, stats: Stats) -> None:
    for p in predicates:
        for s, o in list(g.subject_objects(p)):
            if not isinstance(o, Literal):
                continue
            node = BNode()
            g.remove((s, p, o))
            g.add((s, p, node))
            g.add((node, RC.contenu, o))
            g.add((node, RC.langue, Literal(language)))
            g.add((node, RC.version, Literal(version)))
            stats.add("flat_text_upgraded")


def prune_empty_text_nodes(g: Graph, predicates: tuple[URIRef, ...], stats: Stats) -> None:
    """Remove versioned text nodes left without content (their text was empty)."""
    for p in predicates:
        for s, node in list(g.subject_objects(p)):
            if isinstance(node, BNode) and (node, RC.version, None) in g and (node, RC.contenu, None) not in g:
                g.remove((s, p, node))
                g.remove((node, None, None))
                stats.add("empty_text_node_removed", example=f"<{s}> <{p}>")


def _segment(text: str) -> str:
    return _UNSAFE_SEGMENT_CHARS.sub(lambda m: percent_encode(m.group()), text) or "_"


def _local_name(iri: URIRef) -> str:
    return _segment(re.split(r"[#/]", str(iri).rstrip("#/"))[-1])


def canonicalize_bnodes(
    g: Graph,
    graph_iri: URIRef,
    natural_keys: dict[URIRef, tuple[URIRef, ...]],
    skolemize: bool,
    stats: Stats,
) -> Graph:
    """Replace blank nodes by deterministic identifiers.

    A blank node with exactly one parent gets the path
    ``<parent>/<predicate>/<key>``. ``key`` is the node's natural key when one
    is declared for ``predicate`` and is unambiguous among its siblings,
    otherwise a hash of the node's content. Blank nodes without a single parent
    are identified by a content hash.

    Consequences:
      * identical siblings collapse (deduplication, counted in ``bnodes_merged``);
      * siblings sharing a natural key but differing in content are NOT merged:
        they are reported as ``natural_key_conflict`` and fall back to hashes.

    ``skolemize=True`` mints IRIs (instance data); ``False`` keeps blank nodes
    with stable labels (OWL axioms, which OWL tools expect as blank nodes).
    """
    out_edges: dict[BNode, list] = defaultdict(list)
    incoming: dict[BNode, list] = defaultdict(list)
    for s, p, o in g:
        if isinstance(s, BNode):
            out_edges[s].append((p, o))
        if isinstance(o, BNode):
            incoming[o].append((s, p))
    bnodes = set(out_edges) | set(incoming)
    if not bnodes:
        return g

    old_limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old_limit, 20_000))
    content: dict[BNode, str] = {}

    def content_hash(b: BNode, stack: frozenset = frozenset()) -> str:
        if b in content:
            return content[b]
        if b in stack:  # cycle through blank nodes: break it deterministically
            return "cycle"
        inner = stack | {b}
        parts = sorted(
            f"{p}\x1f{'B' + content_hash(o, inner) if isinstance(o, BNode) else o.n3()}" for p, o in out_edges[b]
        )
        content[b] = hashlib.sha256("\x1e".join(parts).encode("utf-8")).hexdigest()
        return content[b]

    def natural_key(b: BNode, pred: URIRef) -> str | None:
        key = natural_keys.get(pred)
        if not key:
            return None
        values = []
        for kp in key:
            objs = [o for p, o in out_edges[b] if p == kp and isinstance(o, Literal)]
            if len(objs) != 1:
                return None
            values.append(_segment(str(objs[0])))
        return "-".join(values)

    try:
        # Pass 1: path segment of every (node, parent, predicate) edge; detect key
        # conflicts among siblings (same parent + predicate + key, different content).
        segment: dict[tuple, str] = {}
        siblings: dict[tuple, list[BNode]] = defaultdict(list)
        for b in bnodes:
            for parent, pred in incoming.get(b, []):
                key = natural_key(b, pred)
                if key is not None:
                    siblings[(parent, pred, key)].append(b)
                else:
                    segment[(b, parent, pred)] = content_hash(b)[:12]
        for (parent, pred, key), members in siblings.items():
            distinct = {content_hash(b) for b in members}
            if len(distinct) > 1:
                stats.add(
                    "natural_key_conflict", example=f"<{parent}> <{pred}> key={key}: {len(distinct)} different nodes"
                )
            for b in members:
                segment[(b, parent, pred)] = key if len(distinct) == 1 else f"{key}-{content_hash(b)[:8]}"

        # Pass 2: full identities, top-down from named parents. A node reachable
        # from several parents (e.g. a participant name linked from both its Partie
        # and its seat position) takes the most specific path: blank-node parents
        # (deeper in the tree) first, then the lexicographically smallest path.
        identity: dict[BNode, str] = {}

        def ident(b: BNode, stack: frozenset) -> str:
            if b in identity:
                return identity[b]
            candidates = []
            for parent, pred in incoming.get(b, []):
                if parent in stack:
                    continue
                base = ident(parent, stack | {b}) if isinstance(parent, BNode) else str(parent)
                path = f"{base}/{_local_name(pred)}/{segment[(b, parent, pred)]}"
                candidates.append((0 if isinstance(parent, BNode) else 1, path))
            if candidates:
                value = min(candidates)[1]
            else:  # root blank node (no parent), e.g. an anonymous owl:Ontology
                digest = hashlib.sha256(f"{graph_iri}\x1f{content_hash(b)}".encode()).hexdigest()
                value = f"{GENID}{digest[:24]}"
            identity[b] = value
            return value

        mapping: dict[BNode, URIRef | BNode] = {}
        for b in sorted(bnodes, key=str):
            value = ident(b, frozenset())
            if skolemize:
                mapping[b] = URIRef(value)
            else:  # N-Quads blank-node labels are document-wide: scope them to the graph
                mapping[b] = BNode("b" + hashlib.sha256(f"{graph_iri}\x1f{value}".encode()).hexdigest()[:24])
    finally:
        sys.setrecursionlimit(old_limit)

    stats.add("bnodes_skolemized" if skolemize else "bnodes_relabelled", len(bnodes))
    collapsed = Counter(identity.values())
    for value, n in sorted(collapsed.items()):
        if n > 1:
            stats.add("bnodes_merged", n - 1, example=f"{n} identical nodes -> {value}")

    out = Graph()
    for s, p, o in g:
        out.add((mapping.get(s, s), p, mapping.get(o, o)))
    if len(g) - len(out):
        stats.add("duplicate_triples_removed", len(g) - len(out))
    return out


def keep_predicates(g: Graph, predicates: tuple[URIRef, ...], stats: Stats) -> Graph:
    out = Graph()
    keep = set(predicates)
    for triple in g:
        if triple[1] in keep:
            out.add(triple)
    stats.add("triples_filtered_out", len(g) - len(out))
    return out


# ---------------------------------------------------------------------------
# Orchestration for one source
# ---------------------------------------------------------------------------
def normalize_source(source: Source, manifest: Manifest) -> tuple[Graph, Stats, int]:
    """Return (normalised graph, stats, raw triple count)."""
    stats = Stats()
    rules = manifest.normalization
    raw = Graph()
    raw.parse(manifest.file_path(source.path), format=source.rdf_format)
    raw_count = len(raw)

    g = repair_iris(raw, stats)
    clean_literals(g, rules.preserve_whitespace, rules.null_markers, stats)
    rewrite_literals(g, rules.literal_rewrites, stats)
    type_dates(g, rules.date_predicates, stats)
    if source.text_version:
        upgrade_flat_text(g, rules.versioned_text_predicates, source.text_version, rules.language, stats)
    prune_empty_text_nodes(g, rules.versioned_text_predicates, stats)
    g = canonicalize_bnodes(g, source.graph, rules.natural_keys, skolemize=source.kind != "ontology", stats=stats)
    if source.kind == "annotation":
        g = keep_predicates(g, source.keep_predicates, stats)
    return g, stats, raw_count
