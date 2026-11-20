from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import XSD

from rcnum_graphrag.kg.normalize import (
    RC,
    Stats,
    canonicalize_bnodes,
    clean_literal,
    clean_literals,
    parse_date,
    prune_empty_text_nodes,
    repair_iri,
    type_dates,
    upgrade_flat_text,
)

DOC = "http://purl.org/rcnum/doc/"
G = URIRef("http://purl.org/rcnum/graph/test")
KEYS = {RC.texte: (RC.version,), RC.position_participant: (RC.colonne, RC.ligne)}
TEXT_PREDS = (RC.texte, RC.nom_participant)

PREFIXES = "@prefix rc: <http://purl.org/rcnum/onto/rc#> . @prefix doc: <http://purl.org/rcnum/doc/> .\n"


def parse(ttl: str) -> Graph:
    return Graph().parse(data=PREFIXES + ttl, format="turtle")


def canon(g: Graph, skolemize: bool = True, graph: URIRef = G) -> tuple[Graph, Stats]:
    stats = Stats()
    return canonicalize_bnodes(g, graph, KEYS, skolemize=skolemize, stats=stats), stats


# --- literals & IRIs ---------------------------------------------------------
def test_repair_iri_percent_encodes_forbidden_characters():
    assert repair_iri(URIRef("http://x/rc#ses_3 filles")) == URIRef("http://x/rc#ses_3%20filles")
    ok = URIRef("http://x/rc#père_de")
    assert repair_iri(ok) is ok


def test_clean_literal_strips_bom_and_normalises_unicode():
    assert clean_literal(Literal("﻿Aarwangen "), False) == Literal("Aarwangen")
    decomposed = "Genève"  # e + combining grave accent
    assert str(clean_literal(Literal(decomposed), False)) == "Genève"


def test_clean_literal_keeps_layout_whitespace_when_asked():
    assert clean_literal(Literal("\t\tJohan Chaultemps"), True) == Literal("\t\tJohan Chaultemps")


def test_clean_literal_drops_empty_values_but_not_typed_ones():
    assert clean_literal(Literal("   "), False) is None
    assert clean_literal(Literal("\t\t"), True) is None
    typed = Literal(0)
    assert clean_literal(typed, False) is typed


def test_null_markers_are_dropped():
    g = parse('doc:S-1 rc:date "N/A" ; rc:seqno 0 .')
    stats = Stats()
    clean_literals(g, frozenset(), frozenset({"N/A"}), stats)
    assert (None, RC.date, None) not in g
    assert stats.counts["null_marker_dropped"] == 1


# --- dates -------------------------------------------------------------------
def test_parse_date_pads_and_validates():
    assert parse_date("1545-1-4") == "1545-01-04"
    assert parse_date("1545-02-30") is None
    assert parse_date("N/A") is None


def test_type_dates_retypes_and_reports_invalid():
    g = parse('doc:S-1 rc:date "1545-1-4" . doc:S-2 rc:date "1545-13-01" .')
    stats = Stats()
    type_dates(g, frozenset({RC.date}), stats)
    assert g.value(URIRef(DOC + "S-1"), RC.date) == Literal("1545-01-04", datatype=XSD.date)
    assert stats.counts["invalid_date"] == 1


# --- flat text upgrade + skolemisation -----------------------------------------
def test_flat_text_becomes_versioned_node_with_stable_iri():
    g = parse('doc:O-1 rc:texte "Il a été ordonné" .')
    upgrade_flat_text(g, TEXT_PREDS, "unspecified", "frm", Stats())
    out, _ = canon(g)
    node = URIRef(DOC + "O-1/texte/unspecified")
    assert out.value(URIRef(DOC + "O-1"), RC.texte) == node
    assert out.value(node, RC.contenu) == Literal("Il a été ordonné")
    assert out.value(node, RC.version) == Literal("unspecified")


def test_multivalued_links_are_never_fused_by_version():
    """Regression: names listed on a Partie share a version but are distinct values."""
    g = parse('doc:P-1 rc:nom_participant "A. Gervaix", "Pierre Malagnyod", "Glaude Du Pain" .')
    upgrade_flat_text(g, TEXT_PREDS, "unspecified", "frm", Stats())
    out, stats = canon(g)
    names = list(out.objects(URIRef(DOC + "P-1"), RC.nom_participant))
    assert len(names) == 3
    assert all(len(list(out.objects(n, RC.contenu))) == 1 for n in names)
    assert "bnodes_merged" not in stats.counts


def test_identical_siblings_collapse():
    g = parse('doc:O-1 rc:texte [ rc:contenu "x" ; rc:version "1" ], [ rc:contenu "x" ; rc:version "1" ] .')
    out, stats = canon(g)
    assert len(list(out.objects(URIRef(DOC + "O-1"), RC.texte))) == 1
    assert stats.counts["bnodes_merged"] == 1


def test_natural_key_conflict_is_reported_not_merged():
    g = parse('doc:O-1 rc:texte [ rc:contenu "a" ; rc:version "1" ], [ rc:contenu "b" ; rc:version "1" ] .')
    out, stats = canon(g)
    texts = list(out.objects(URIRef(DOC + "O-1"), RC.texte))
    assert len(texts) == 2
    assert stats.counts["natural_key_conflict"] == 1
    assert all(len(list(out.objects(t, RC.contenu))) == 1 for t in texts)


def test_shared_node_takes_most_specific_parent_path():
    """A name linked from both a Partie and its seat position lives under the position."""
    g = Graph()
    partie, pos, name = URIRef(DOC + "P-1"), BNode(), BNode()
    g.add((partie, RC.position_participant, pos))
    g.add((pos, RC.colonne, Literal(2)))
    g.add((pos, RC.ligne, Literal(3)))
    g.add((pos, RC.nom_participant, name))
    g.add((partie, RC.nom_participant, name))
    g.add((name, RC.contenu, Literal("Jo. Coquet")))
    g.add((name, RC.version, Literal("3b")))
    out, _ = canon(g)
    node = out.value(partie, RC.nom_participant)
    assert str(node).startswith(DOC + "P-1/position_participant/2-3/nom_participant/")
    assert out.value(out.value(partie, RC.position_participant), RC.nom_participant) == node


def test_same_value_in_two_parents_stays_separate():
    g = parse(
        'doc:P-1 rc:nom_participant [ rc:contenu "Jo. Coquet" ; rc:version "3b" ] .'
        'doc:P-2 rc:nom_participant [ rc:contenu "Jo. Coquet" ; rc:version "3b" ] .'
    )
    out, _ = canon(g)
    a = out.value(URIRef(DOC + "P-1"), RC.nom_participant)
    b = out.value(URIRef(DOC + "P-2"), RC.nom_participant)
    assert a != b


def test_canonicalisation_is_deterministic():
    ttl = 'doc:O-1 rc:texte [ rc:contenu "x" ; rc:version "1" ] ; rc:lemme [ rc:contenu "y" ] .'
    first, _ = canon(parse(ttl))
    second, _ = canon(parse(ttl))  # fresh parse = fresh random blank-node ids
    assert set(first) == set(second)


def test_ontology_blank_nodes_keep_stable_graph_scoped_labels():
    ttl = '<http://x/A> <http://x/p> [ <http://x/q> "v" ] .'
    a, _ = canon(parse(ttl), skolemize=False, graph=URIRef("http://g/1"))
    b, _ = canon(parse(ttl), skolemize=False, graph=URIRef("http://g/1"))
    c, _ = canon(parse(ttl), skolemize=False, graph=URIRef("http://g/2"))
    node = lambda g: next(g.objects(URIRef("http://x/A"), URIRef("http://x/p")))
    assert isinstance(node(a), BNode)
    assert node(a) == node(b)
    assert node(a) != node(c)


def test_empty_text_nodes_are_pruned():
    g = parse('doc:O-1 rc:texte [ rc:version "1" ; rc:langue "frm" ], [ rc:contenu "ok" ; rc:version "3b" ] .')
    prune_empty_text_nodes(g, TEXT_PREDS, Stats())
    texts = list(g.objects(URIRef(DOC + "O-1"), RC.texte))
    assert len(texts) == 1
    assert g.value(texts[0], RC.version) == Literal("3b")
