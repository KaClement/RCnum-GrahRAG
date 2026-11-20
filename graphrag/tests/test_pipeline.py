"""End-to-end tests on a miniature landing zone."""

import gzip
import json
import shutil
from pathlib import Path

import pytest

from rcnum_graphrag.kg.manifest import Manifest, ManifestError
from rcnum_graphrag.kg.release import build

SHAPES = Path(__file__).parents[1] / "kg" / "shapes" / "rcnum.shacl.ttl"

ONTOLOGY = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rc: <http://purl.org/rcnum/onto/rc#> .
rc:Registre a owl:Class . rc:Seance a owl:Class . rc:Partie a owl:Class . rc:Objet a owl:Class .
"""

REGISTER = """@prefix rc: <http://purl.org/rcnum/onto/rc#> .
@prefix doc: <http://purl.org/rcnum/doc/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
doc:REG-40 a rc:Registre ; rdfs:label "REGISTRE 40" ; rc:no_registre 40 ; rc:séance doc:S-40-1 .
doc:S-40-1 a rc:Seance ; rc:date "1546-1-5" ; rc:date_txt "Mardi v januarii" ; rc:seqno 1 ;
    rc:partie doc:P-40-1-1 ; rc:objet doc:O-40-1-1 .
doc:P-40-1-1 a rc:Partie ; rc:folio_debut "40_f3v" ; rc:objet doc:O-40-1-1 ;
    rc:nom_participant "A. Gervaix", "P. Vernaz" ;
    rc:position_participant [ rc:colonne 1 ; rc:ligne 1 ; rc:nom_participant "A. Gervaix" ] .
doc:O-40-1-1 a rc:Objet ; rdfs:label "Moquediouz, detenuz" ; rc:seqno 1 ;
    rc:lemme "Moquediouz, detenuz" ; rc:texte "— Sur ce aussi que led. Moquediouz ..." .
"""

MANIFEST = """
version: 1
landing_dir: landing
defaults: {source: test, license: test, language: frm}
graph_base: "http://purl.org/rcnum/graph/"
meta_graph: "http://purl.org/rcnum/graph/meta"
prefixes:
  rc: "http://purl.org/rcnum/onto/rc#"
normalization:
  preserve_whitespace: [rc:ln_participant]
  date_predicates: [rc:date]
  null_markers: ["N/A"]
  literal_rewrites:
    - {predicate: rc:folio_debut, pattern: '^(\\d+_f\\d+[a-z]?)v$', replace: '\\1v°'}
  versioned_text_predicates: [rc:texte, rc:lemme, rc:titre, rc:date_txt, rc:nom_participant]
  natural_keys:
    rc:texte: [rc:version]
    rc:lemme: [rc:version]
    rc:date_txt: [rc:version]
    rc:position_participant: [rc:colonne, rc:ligne]
shared_entity_classes: [rc:Registre]
sources:
  - {id: onto, path: onto.ttl, kind: ontology, graph: ontology/rc}
  - {id: reg, path: reg.ttl, kind: instances, graph: registre/1546, text_version: unspecified}
excluded:
  - {path: old.ttl, reason: superseded}
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    landing = tmp_path / "data" / "landing"
    landing.mkdir(parents=True)
    (landing / "onto.ttl").write_text(ONTOLOGY, encoding="utf-8")
    (landing / "reg.ttl").write_text(REGISTER, encoding="utf-8")
    (landing / "old.ttl").write_text(REGISTER, encoding="utf-8")
    (tmp_path / "data" / "manifest.yaml").write_text(MANIFEST, encoding="utf-8")
    Manifest.load(tmp_path / "data" / "manifest.yaml").write_lock()
    return tmp_path


def run(project: Path):
    return build(project / "data" / "manifest.yaml", SHAPES, project / "build", log=lambda _: None)


def test_build_passes_and_writes_release(project):
    result = run(project)
    assert result.passed, [f.as_dict() for f in result.findings if f.severity == "error"]
    release = json.loads((result.directory / "release.json").read_text())
    assert set(release["graphs"]) == {
        "http://purl.org/rcnum/graph/ontology/rc",
        "http://purl.org/rcnum/graph/registre/1546",
    }
    quads = gzip.decompress((result.directory / "kg.nq.gz").read_bytes()).decode()
    assert '"1546-01-05"^^<http://www.w3.org/2001/XMLSchema#date>' in quads
    assert '"40_f3v°"' in quads
    assert "<http://purl.org/rcnum/doc/O-40-1-1/texte/unspecified>" in quads
    instance_quads = [q for q in quads.splitlines() if q.endswith("<http://purl.org/rcnum/graph/registre/1546> .")]
    assert instance_quads and not any("_:" in q for q in instance_quads)  # instance data fully skolemised
    assert (project / "build" / "LATEST").read_text().strip() == result.release_id


def test_release_id_is_deterministic(project):
    first = run(project).release_id
    shutil.rmtree(project / "build")
    assert run(project).release_id == first


def test_unmanaged_file_fails(project):
    (project / "data" / "landing" / "surprise.ttl").write_text(ONTOLOGY)
    with pytest.raises(ManifestError, match="unmanaged file"):
        run(project)


def test_changed_file_requires_relock(project):
    (project / "data" / "landing" / "reg.ttl").write_text(REGISTER + "\n# edited\n")
    with pytest.raises(ManifestError, match="changed since last lock"):
        run(project)


def test_same_entity_from_two_sources_is_an_error(project):
    manifest = project / "data" / "manifest.yaml"
    manifest.write_text(
        manifest.read_text().replace(
            "excluded:\n  - {path: old.ttl, reason: superseded}",
            "  - {id: old, path: old2.ttl, kind: instances, graph: registre/old, text_version: unspecified}\n"
            "excluded:\n  - {path: old.ttl, reason: superseded}",
        )
    )
    # same entities, different bytes (otherwise the identical-file check fires first)
    (project / "data" / "landing" / "old2.ttl").write_text(REGISTER.replace("detenuz", "détenus"))
    Manifest.load(manifest).write_lock()
    result = run(project)
    assert not result.passed
    assert any(f.code == "entity_in_multiple_sources" for f in result.findings)
    assert not (result.directory / "kg.nq.gz").exists()


def test_identical_files_ingested_twice_fail(project):
    manifest = project / "data" / "manifest.yaml"
    manifest.write_text(
        manifest.read_text().replace(
            "excluded:\n  - {path: old.ttl, reason: superseded}",
            "  - {id: old, path: old.ttl, kind: instances, graph: registre/old}\nexcluded: []",
        )
    )
    with pytest.raises(ManifestError, match="identical files ingested twice"):
        run(project)


def test_shacl_violation_blocks_release(project):
    landing = project / "data" / "landing" / "reg.ttl"
    landing.write_text(REGISTER.replace("rc:seqno 1 ;\n    rc:lemme", "rc:seqno 1, 2 ;\n    rc:lemme"))
    Manifest.load(project / "data" / "manifest.yaml").write_lock()
    result = run(project)
    assert not result.passed
    assert any(f.code == "shacl:MaxCountConstraintComponent" and f.severity == "error" for f in result.findings)
