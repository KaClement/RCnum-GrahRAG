"""Build a release: normalise every source, run quality gates, write artefacts.

A release directory contains:
  kg.nq.gz       all named graphs + provenance graph, sorted N-Quads (only if the gates pass)
  release.json   machine-readable manifest of the release
  report.md      human-readable validation report
  report.json    all findings

The release id is a hash of the data quads, so identical inputs always produce
the same id, and any change in the data produces a new one.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, PROV, RDF, VOID, XSD

from . import __version__
from .checks import (
    Finding,
    check_annotation_targets,
    check_cross_graph_duplicates,
    check_entity_ownership,
    check_vocabulary,
    findings_from_stats,
    run_shacl,
)
from .manifest import Manifest, Source
from .normalize import Stats, normalize_source

RCM = Namespace("http://purl.org/rcnum/meta#")
RELEASE_BASE = "http://purl.org/rcnum/release/"


@dataclass
class BuildResult:
    release_id: str
    directory: Path
    passed: bool
    findings: list[Finding]


def _nquads(g: Graph, graph_iri: URIRef) -> list[str]:
    suffix = f" <{graph_iri}> .\n"
    text = g.serialize(format="nt11", encoding="utf-8").decode("utf-8")
    return [line[:-2].rstrip() + suffix for line in text.splitlines(keepends=True) if line.strip()]


def build(
    manifest_path: Path,
    shapes_path: Path,
    out_dir: Path,
    skip_shacl: bool = False,
    log: Callable[[str], None] = print,
) -> BuildResult:
    started = time.monotonic()
    manifest = Manifest.load(manifest_path)
    log(f"Checking landing zone {manifest.landing_dir} ...")
    checksums = manifest.check_landing()
    log(f"  {len(manifest.sources)} sources, {len(manifest.excluded)} excluded files, checksums match")

    graphs: dict[Source, Graph] = {}
    per_source: dict[str, dict] = {}
    findings: list[Finding] = []
    for source in manifest.sources:
        log(f"Normalising {source.id:<16} {source.path}")
        try:
            g, stats, raw_count = normalize_source(source, manifest)
        except Exception as exc:  # noqa: BLE001 - any parse failure is reported, build continues
            findings.append(Finding("error", "parse_error", f"{type(exc).__name__}: {exc}"[:500], graph=source.id))
            continue
        graphs[source] = g
        findings.extend(findings_from_stats(source, stats))
        per_source[source.id] = _source_summary(source, checksums[source.path], raw_count, len(g), stats)
        log(f"  {raw_count:>8} raw -> {len(g):>8} triples")

    log("Running cross-source checks ...")
    findings += check_entity_ownership(graphs, manifest)
    findings += check_annotation_targets(graphs, manifest)
    findings += check_vocabulary(graphs, manifest)
    findings += check_cross_graph_duplicates(graphs)
    if skip_shacl:
        findings.append(Finding("warning", "shacl_skipped", "SHACL validation was skipped (--skip-shacl)"))
    else:
        log("Running SHACL validation ...")
        findings += run_shacl(graphs, shapes_path, manifest)

    findings.sort(key=lambda f: ("error", "warning", "info").index(f.severity))
    errors = [f for f in findings if f.severity == "error"]

    # -- serialise ------------------------------------------------------------
    lines: list[str] = []
    for source in sorted(graphs, key=lambda s: str(s.graph)):
        lines.extend(_nquads(graphs[source], source.graph))
    lines.sort()
    release_id = hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()[:12]
    created = datetime.now(UTC).replace(microsecond=0).isoformat()

    directory = out_dir / release_id
    directory.mkdir(parents=True, exist_ok=True)
    passed = not errors and len(graphs) == len(manifest.sources)

    release = {
        "release_id": release_id,
        "status": "passed" if passed else "failed",
        "created_at": created,
        "pipeline_version": __version__,
        "manifest": str(manifest_path),
        "union_default_graph": True,
        "graphs": {str(s.graph): per_source[s.id]["triples"] for s in graphs},
        "meta_graph": str(manifest.meta_graph),
        "total_triples": len(lines),
        "sources": per_source,
        "excluded": manifest.excluded,
        "findings": {sev: sum(1 for f in findings if f.severity == sev) for sev in ("error", "warning", "info")},
        "build_seconds": round(time.monotonic() - started, 1),
    }

    if passed:
        meta = _provenance_graph(manifest, graphs, per_source, release_id, created)
        lines_meta = sorted(_nquads(meta, manifest.meta_graph))
        with open(directory / "kg.nq.gz", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
            for line in lines + lines_meta:
                gz.write(line.encode("utf-8"))
        release["meta_triples"] = len(lines_meta)

    (directory / "release.json").write_text(json.dumps(release, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (directory / "report.json").write_text(
        json.dumps([f.as_dict() for f in findings], indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (directory / "report.md").write_text(_render_report(release, findings), encoding="utf-8")
    if passed:
        (out_dir / "LATEST").write_text(release_id + "\n", encoding="utf-8")
    return BuildResult(release_id, directory, passed, findings)


def _source_summary(source: Source, sha256: str, raw: int, final: int, stats: Stats) -> dict:
    return {
        "path": source.path,
        "kind": source.kind,
        "graph": str(source.graph),
        "sha256": sha256,
        "source": source.source,
        "license": source.license,
        "text_version": source.text_version,
        "raw_triples": raw,
        "triples": final,
        "normalization": stats.as_dict(),
    }


def _provenance_graph(manifest, graphs, per_source, release_id, created) -> Graph:
    g = Graph()
    release = URIRef(RELEASE_BASE + release_id)
    g.add((release, RDF.type, PROV.Entity))
    g.add((release, RDF.type, VOID.Dataset))
    g.add((release, DCTERMS.identifier, Literal(release_id)))
    g.add((release, PROV.generatedAtTime, Literal(created, datatype=XSD.dateTime)))
    g.add((release, RCM.pipelineVersion, Literal(__version__)))
    for source in graphs:
        info = per_source[source.id]
        node = source.graph
        g.add((release, VOID.subset, node))
        g.add((node, RDF.type, VOID.Dataset))
        g.add((node, RDF.type, PROV.Entity))
        g.add((node, DCTERMS.identifier, Literal(source.id)))
        g.add((node, RCM.kind, Literal(source.kind)))
        g.add((node, DCTERMS.source, Literal(source.source)))
        g.add((node, DCTERMS.license, Literal(source.license)))
        g.add((node, RCM.sourceFile, Literal(source.path)))
        g.add((node, RCM.sha256, Literal(info["sha256"])))
        g.add((node, VOID.triples, Literal(info["triples"], datatype=XSD.integer)))
        if source.text_version:
            g.add((node, RCM.textVersion, Literal(source.text_version)))
        if source.note:
            g.add((node, DCTERMS.description, Literal(source.note)))
    return g


def _render_report(release: dict, findings: list[Finding]) -> str:
    out = [
        f"# Knowledge-graph release `{release['release_id']}`",
        "",
        f"- **Status:** {release['status'].upper()}",
        (
            f"- **Created:** {release['created_at']} (pipeline {release['pipeline_version']}, "
            f"{release['build_seconds']} s)"
        ),
        f"- **Triples:** {release['total_triples']:,} in {len(release['graphs'])} named graphs",
        (
            f"- **Findings:** {release['findings']['error']} errors, {release['findings']['warning']} warnings, "
            f"{release['findings']['info']} info"
        ),
        "",
        "## Sources",
        "",
        "| Source | Kind | Graph | Raw | Final | Normalisation |",
        "|---|---|---|---:|---:|---|",
    ]
    for sid, s in release["sources"].items():
        actions = ", ".join(f"{k}: {v['count']}" for k, v in s["normalization"].items()) or "-"
        graph = s["graph"].rsplit("/graph/", 1)[-1]
        out.append(f"| `{sid}` | {s['kind']} | `{graph}` | {s['raw_triples']:,} | {s['triples']:,} | {actions} |")

    out += ["", "## Excluded files", "", "| File | Reason |", "|---|---|"]
    out += [f"| `{path}` | {reason} |" for path, reason in release["excluded"].items()]

    for severity in ("error", "warning", "info"):
        items = [f for f in findings if f.severity == severity]
        if not items:
            continue
        out += ["", f"## {severity.capitalize()}s ({len(items)})", ""]
        for f in items:
            where = f" — `{f.graph}`" if f.graph else ""
            out.append(f"### `{f.code}` × {f.count}{where}")
            out.append("")
            out.append(f.message)
            if f.examples:
                out.append("")
                out += [f"- `{e}`" for e in f.examples]
            out.append("")
    return "\n".join(out).rstrip() + "\n"
