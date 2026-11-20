"""Quality gates run on the normalised graphs before a release is written."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SH

from .manifest import Manifest, Source
from .normalize import MAX_EXAMPLES, Stats

SEVERITIES = ("error", "warning", "info")
_BUILTIN_NAMESPACES = (
    str(RDF),
    str(RDFS),
    str(OWL),
    "http://www.w3.org/2001/XMLSchema#",
    "http://www.w3.org/2004/02/skos/core#",
    "http://purl.org/dc/",
    "http://www.w3.org/ns/prov#",
)

# How each normalisation counter is reported.
STAT_SEVERITY = {
    "ill_typed_literal": ("error", "Literal value does not match its datatype"),
    "invalid_date": ("error", "Date could not be parsed"),
    "natural_key_conflict": (
        "error",
        (
            "Several different nodes claim the same natural key (e.g. two texts "
            "of the same version); kept apart, must be fixed upstream"
        ),
    ),
    "iri_repaired": ("warning", "Invalid IRI characters percent-encoded (fix upstream)"),
    "null_marker_dropped": ("info", "Null marker (e.g. 'N/A') removed: value unknown"),
    "literal_rewritten": ("info", "Literal rewritten by a manifest rule"),
    "empty_text_node_removed": ("info", "Versioned text node with empty content removed"),
    "empty_literal_dropped": ("info", "Empty/whitespace-only literal removed"),
    "bnodes_merged": ("info", "Identical blank-node structures merged (deduplication)"),
    "duplicate_triples_removed": ("info", "Duplicate triples removed after canonicalisation"),
}


@dataclass
class Finding:
    severity: str
    code: str
    message: str
    count: int = 1
    examples: list[str] = field(default_factory=list)
    graph: str | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, [])}


def findings_from_stats(source: Source, stats: Stats) -> list[Finding]:
    out = []
    for key, (severity, message) in STAT_SEVERITY.items():
        if stats.counts.get(key):
            out.append(Finding(severity, key, message, stats.counts[key], stats.examples.get(key, []), source.id))
    return out


def check_entity_ownership(graphs: dict[Source, Graph], manifest: Manifest) -> list[Finding]:
    """An entity must be described by one source graph, except shared classes."""
    owners: dict[URIRef, set[Source]] = defaultdict(set)
    classes: dict[URIRef, set[URIRef]] = defaultdict(set)
    for source, g in graphs.items():
        if source.kind != "instances":
            continue
        for s, o in g.subject_objects(RDF.type):
            if isinstance(s, URIRef) and o != OWL.NamedIndividual:
                owners[s].add(source)
                classes[s].add(o)

    duplicated: Counter = Counter()
    dup_examples: dict[str, list[str]] = defaultdict(list)
    conflicts: list[str] = []
    for entity, sources in owners.items():
        if len(sources) < 2:
            continue
        if classes[entity] & manifest.shared_entity_classes:
            conflicts.extend(_shared_entity_conflicts(entity, sources, graphs, manifest))
            continue
        key = " + ".join(sorted(s.id for s in sources))
        duplicated[key] += 1
        if len(dup_examples[key]) < MAX_EXAMPLES:
            dup_examples[key].append(manifest.shorten(str(entity)))

    findings = [
        Finding(
            "error",
            "entity_in_multiple_sources",
            f"Same entities described by several sources ({key}); one of them is a duplicate",
            n,
            dup_examples[key],
        )
        for key, n in duplicated.items()
    ]
    if conflicts:
        findings.append(
            Finding(
                "error",
                "shared_entity_conflict",
                "Shared entity has contradicting single values across sources",
                len(conflicts),
                conflicts[:MAX_EXAMPLES],
            )
        )
    return findings


def _shared_entity_conflicts(entity, sources, graphs, manifest) -> list[str]:
    values: dict[URIRef, dict[str, set]] = defaultdict(dict)
    for source in sources:
        for p, o in graphs[source].predicate_objects(entity):
            if isinstance(o, Literal):
                values[p].setdefault(source.id, set()).add(o)
    out = []
    for p, per_source in values.items():
        if all(len(v) == 1 for v in per_source.values()) and len({next(iter(v)) for v in per_source.values()}) > 1:
            detail = ", ".join(f"{sid}={next(iter(v))}" for sid, v in sorted(per_source.items()))
            out.append(f"{manifest.shorten(str(entity))} {manifest.shorten(str(p))}: {detail}")
    return out


def check_annotation_targets(graphs: dict[Source, Graph], manifest: Manifest) -> list[Finding]:
    """Annotation triples must hang off nodes that exist in a data graph."""
    known: set = set()
    for source, g in graphs.items():
        if source.kind == "instances":
            known.update(g.subjects())
    findings = []
    for source, g in graphs.items():
        if source.kind != "annotation":
            continue
        dangling = sorted({str(s) for s in g.subjects() if s not in known})
        if dangling:
            findings.append(
                Finding(
                    "error",
                    "annotation_target_missing",
                    "Annotation attached to a node that no data graph defines",
                    len(dangling),
                    [manifest.shorten(d) for d in dangling[:MAX_EXAMPLES]],
                    source.id,
                )
            )
    return findings


def check_vocabulary(graphs: dict[Source, Graph], manifest: Manifest) -> list[Finding]:
    """Classes and properties used by data but declared in no ingested ontology."""
    declared: set = set()
    for source, g in graphs.items():
        if source.kind == "ontology":
            declared.update(s for s in g.subjects(RDF.type, None) if isinstance(s, URIRef))

    usage: Counter = Counter()
    for source, g in graphs.items():
        if source.kind == "ontology":
            continue
        for _, p, o in g:
            usage[p] += 1
            if p == RDF.type and isinstance(o, URIRef):
                usage[o] += 1
    missing = {t: n for t, n in usage.items() if t not in declared and not str(t).startswith(_BUILTIN_NAMESPACES)}
    if not missing:
        return []
    top = sorted(missing.items(), key=lambda kv: -kv[1])
    return [
        Finding(
            "warning",
            "undeclared_vocabulary",
            "Classes/properties used in data but not declared in the ingested ontologies",
            len(missing),
            [f"{manifest.shorten(str(t))} (used {n}x)" for t, n in top[:15]],
        )
    ]


def check_cross_graph_duplicates(graphs: dict[Source, Graph]) -> list[Finding]:
    seen: Counter = Counter()
    for g in graphs.values():
        seen.update(g)
    dups = sum(1 for n in seen.values() if n > 1)
    if not dups:
        return []
    return [
        Finding(
            "info",
            "cross_graph_duplicate_triples",
            "Triples asserted in more than one graph (collapsed in the union default graph)",
            dups,
        )
    ]


def run_shacl(graphs: dict[Source, Graph], shapes_path: Path, manifest: Manifest) -> list[Finding]:
    from pyshacl import validate

    data = Graph()
    for source, g in graphs.items():
        if source.kind != "ontology":
            data += g
    shapes = Graph().parse(shapes_path, format="turtle")
    _, report, _ = validate(
        data,
        shacl_graph=shapes,
        inference="none",
        abort_on_first=False,
        allow_warnings=True,
        meta_shacl=False,
        advanced=False,
    )

    # Group results by (severity, shape, path, constraint): one finding per rule, with examples.
    grouped: dict[tuple, list[str]] = defaultdict(list)
    messages: dict[tuple, str] = {}
    for result in report.subjects(RDF.type, SH.ValidationResult):
        severity = "error" if report.value(result, SH.resultSeverity) == SH.Violation else "warning"
        path = report.value(result, SH.resultPath)
        component = str(report.value(result, SH.sourceConstraintComponent)).split("#")[-1]
        shape = report.value(result, SH.sourceShape)
        node_shape = next(iter(shapes.subjects(SH.property, shape)), shape) if shape is not None else None
        focus = report.value(result, SH.focusNode)
        value = report.value(result, SH.value)
        custom = shapes.value(shape, SH.message) if shape is not None else None
        key = (severity, manifest.shorten(str(node_shape)), manifest.shorten(str(path)) if path else "-", component)
        messages.setdefault(key, str(custom) if custom else component.replace("ConstraintComponent", " constraint"))
        grouped[key].append(manifest.shorten(str(focus)) + (f" -> {value.n3()[:80]}" if value is not None else ""))

    return [
        Finding(
            severity, f"shacl:{component}", f"{node_shape} {path}: {messages[key]}", len(ex), sorted(ex)[:MAX_EXAMPLES]
        )
        for key, ex in sorted(grouped.items())
        for severity, node_shape, path, component in [key]
    ]
