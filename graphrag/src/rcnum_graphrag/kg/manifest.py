"""Source manifest: which landing files are ingested, how, and into which graph."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from rdflib import URIRef

KINDS = {"ontology", "instances", "annotation"}
RDF_SUFFIXES = {".ttl": "turtle", ".owl": "xml", ".rdf": "xml", ".nt": "nt", ".nq": "nquads"}


class ManifestError(ValueError):
    """The manifest or the landing zone is inconsistent."""


@dataclass(frozen=True)
class Source:
    id: str
    path: str
    kind: str
    graph: URIRef
    source: str
    license: str
    text_version: str | None = None
    keep_predicates: tuple[URIRef, ...] = ()
    note: str | None = None

    @property
    def rdf_format(self) -> str:
        return RDF_SUFFIXES[Path(self.path).suffix.lower()]


@dataclass(frozen=True)
class LiteralRewrite:
    predicate: URIRef
    pattern: re.Pattern
    replace: str
    reason: str


@dataclass(frozen=True)
class Normalization:
    preserve_whitespace: frozenset[URIRef]
    date_predicates: frozenset[URIRef]
    versioned_text_predicates: tuple[URIRef, ...]
    natural_keys: dict[URIRef, tuple[URIRef, ...]]
    language: str
    null_markers: frozenset[str] = frozenset()
    literal_rewrites: tuple[LiteralRewrite, ...] = ()


@dataclass
class Manifest:
    root: Path  # directory containing manifest.yaml
    landing_dir: Path
    graph_base: str
    meta_graph: URIRef
    prefixes: dict[str, str]
    normalization: Normalization
    shared_entity_classes: frozenset[URIRef]
    sources: list[Source]
    excluded: dict[str, str]
    lock_path: Path = field(init=False)

    def __post_init__(self) -> None:
        self.lock_path = self.root / "manifest.lock.json"

    # -- loading -------------------------------------------------------------
    @classmethod
    def load(cls, path: str | Path) -> Manifest:
        path = Path(path).resolve()
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw.get("version") != 1:
            raise ManifestError(f"{path}: unsupported manifest version {raw.get('version')!r}")

        prefixes: dict[str, str] = raw.get("prefixes", {})

        def iri(term: str) -> URIRef:
            if term.startswith(("http://", "https://", "urn:")):
                return URIRef(term)
            prefix, sep, local = term.partition(":")
            if not sep or prefix not in prefixes:
                raise ManifestError(f"Unknown prefix in {term!r}")
            return URIRef(prefixes[prefix] + local)

        defaults = raw.get("defaults", {})
        norm = raw.get("normalization", {})
        normalization = Normalization(
            preserve_whitespace=frozenset(iri(t) for t in norm.get("preserve_whitespace", [])),
            date_predicates=frozenset(iri(t) for t in norm.get("date_predicates", [])),
            versioned_text_predicates=tuple(iri(t) for t in norm.get("versioned_text_predicates", [])),
            natural_keys={iri(p): tuple(iri(t) for t in key) for p, key in norm.get("natural_keys", {}).items()},
            language=defaults.get("language", "und"),
            null_markers=frozenset(norm.get("null_markers", [])),
            literal_rewrites=tuple(
                LiteralRewrite(iri(r["predicate"]), re.compile(r["pattern"]), r["replace"], r.get("reason", ""))
                for r in norm.get("literal_rewrites", [])
            ),
        )

        graph_base = raw["graph_base"]
        sources: list[Source] = []
        seen_ids: set[str] = set()
        seen_paths: set[str] = set()
        seen_graphs: set[str] = set()
        for entry in raw.get("sources", []):
            sid = entry["id"]
            kind = entry["kind"]
            if kind not in KINDS:
                raise ManifestError(f"{sid}: unknown kind {kind!r} (expected one of {sorted(KINDS)})")
            if Path(entry["path"]).suffix.lower() not in RDF_SUFFIXES:
                raise ManifestError(f"{sid}: unsupported file type {entry['path']!r}")
            for value, seen, label in (
                (sid, seen_ids, "id"),
                (entry["path"], seen_paths, "path"),
                (entry["graph"], seen_graphs, "graph"),
            ):
                if value in seen:
                    raise ManifestError(f"Duplicate source {label}: {value!r}")
                seen.add(value)
            if kind == "annotation" and not entry.get("keep_predicates"):
                raise ManifestError(f"{sid}: annotation sources must declare keep_predicates")
            sources.append(
                Source(
                    id=sid,
                    path=entry["path"],
                    kind=kind,
                    graph=URIRef(graph_base + entry["graph"]),
                    source=entry.get("source", defaults.get("source", "")),
                    license=entry.get("license", defaults.get("license", "")),
                    text_version=entry.get("text_version"),
                    keep_predicates=tuple(iri(t) for t in entry.get("keep_predicates", [])),
                    note=entry.get("note"),
                )
            )

        excluded: dict[str, str] = {}
        for entry in raw.get("excluded", []):
            if entry["path"] in seen_paths:
                raise ManifestError(f"{entry['path']} is both a source and excluded")
            if entry["path"] in excluded:
                raise ManifestError(f"{entry['path']} is excluded twice")
            if not entry.get("reason"):
                raise ManifestError(f"{entry['path']}: an exclusion needs a reason")
            excluded[entry["path"]] = entry["reason"]

        return cls(
            root=path.parent,
            landing_dir=(path.parent / raw.get("landing_dir", "landing")).resolve(),
            graph_base=graph_base,
            meta_graph=URIRef(raw["meta_graph"]),
            prefixes=prefixes,
            normalization=normalization,
            shared_entity_classes=frozenset(iri(t) for t in raw.get("shared_entity_classes", [])),
            sources=sources,
            excluded=excluded,
        )

    # -- landing zone --------------------------------------------------------
    def landing_files(self) -> set[str]:
        return {
            p.relative_to(self.landing_dir).as_posix()
            for p in self.landing_dir.rglob("*")
            if p.is_file() and not p.name.startswith(".")
        }

    def file_path(self, rel: str) -> Path:
        return self.landing_dir / rel

    def compute_checksums(self) -> dict[str, str]:
        return {rel: sha256_file(self.file_path(rel)) for rel in sorted(self.landing_files())}

    def write_lock(self) -> dict[str, str]:
        checksums = self.compute_checksums()
        self.lock_path.write_text(json.dumps(checksums, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return checksums

    def read_lock(self) -> dict[str, str]:
        if not self.lock_path.exists():
            raise ManifestError(f"{self.lock_path.name} missing: run `rcnum-kg lock` to record checksums")
        return json.loads(self.lock_path.read_text(encoding="utf-8"))

    def check_landing(self) -> dict[str, str]:
        """Fail unless landing zone, manifest and lock file agree. Returns checksums."""
        problems: list[str] = []
        present = self.landing_files()
        declared = {s.path for s in self.sources} | set(self.excluded)

        for rel in sorted(present - declared):
            problems.append(f"unmanaged file in landing zone (add it to sources or excluded): {rel}")
        for rel in sorted({s.path for s in self.sources} - present):
            problems.append(f"source file missing from landing zone: {rel}")
        for rel in sorted(set(self.excluded) - present):
            problems.append(f"excluded file no longer in landing zone (remove the entry): {rel}")

        lock = self.read_lock()
        checksums = self.compute_checksums()
        for rel, digest in checksums.items():
            if rel not in lock:
                problems.append(f"not in lock file (run `rcnum-kg lock`): {rel}")
            elif lock[rel] != digest:
                problems.append(f"changed since last lock (review, then `rcnum-kg lock`): {rel}")
        for rel in sorted(set(lock) - set(checksums)):
            problems.append(f"in lock file but missing on disk: {rel}")

        # Two ingested sources with identical bytes is always a mistake.
        by_digest: dict[str, list[str]] = {}
        for s in self.sources:
            if s.path in checksums:
                by_digest.setdefault(checksums[s.path], []).append(s.path)
        for paths in by_digest.values():
            if len(paths) > 1:
                problems.append(f"identical files ingested twice: {', '.join(paths)}")

        if problems:
            raise ManifestError("Landing zone check failed:\n  - " + "\n  - ".join(problems))
        return checksums

    def shorten(self, term: str) -> str:
        """Render an IRI with the manifest prefixes (for reports)."""
        for prefix, ns in sorted(self.prefixes.items(), key=lambda kv: -len(kv[1])):
            if term.startswith(ns):
                return f"{prefix}:{term[len(ns) :]}"
        return f"<{term}>"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
