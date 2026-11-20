"""MCP server building blocks (no network)."""

import re

import pytest

from rcnum_graphrag.mcp_server.annotations import parse_mentions
from rcnum_graphrag.mcp_server.lexicon import Entry, Lexicon, person_forms
from rcnum_graphrag.mcp_server.server import BearerAuth
from rcnum_graphrag.mcp_server.sparql import (
    QueryError,
    accent_insensitive_regex,
    compact,
    expand,
    fold,
    sparql_string,
    validate_read_query,
    with_prologue,
)


# --- terms & injection safety ---------------------------------------------------
def test_expand_and_compact_round_trip():
    iri = expand("doc:O-39-001-01")
    assert iri == "http://purl.org/rcnum/doc/O-39-001-01"
    assert compact(iri) == "doc:O-39-001-01"
    assert expand("<http://purl.org/rcnum/personne/3187>") == "http://purl.org/rcnum/personne/3187"


@pytest.mark.parametrize("bad", ["doc:x> } DROP ALL {", "http://x/a b", "nope:1", "plainword"])
def test_expand_rejects_unsafe_or_unknown_terms(bad):
    with pytest.raises(QueryError):
        expand(bad)


def test_sparql_string_escapes_quotes_and_backslashes():
    assert sparql_string('a"b\\c\n') == '"a\\"b\\\\c\\n"'


def test_accent_insensitive_regex_matches_variants_and_escapes():
    pattern = accent_insensitive_regex("Genève")
    for text in ("Genève", "GENEVE", "geneve"):
        assert re.search(pattern, text, re.IGNORECASE)
    assert re.search(accent_insensitive_regex("l'église"), "l’Église", re.IGNORECASE)
    assert accent_insensitive_regex("a.b(") == r"[aàâäáã]\.b\("


def test_fold():
    assert fold("  Corracterie-L’Evesque ") == "corracterie-l'evesque"
    assert fold("CHÂTELAIN") == "chatelain"


# --- read-only validation ---------------------------------------------------------
@pytest.mark.parametrize(
    "query,form",
    [
        ("SELECT * WHERE { ?s ?p ?o } LIMIT 1", "SELECT"),
        ("ASK { ?s a rc:Objet }", "ASK"),
        ("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o } LIMIT 1", "CONSTRUCT"),
        ("DESCRIBE doc:S-39-1", "DESCRIBE"),
    ],
)
def test_read_queries_are_accepted(query, form):
    assert validate_read_query(with_prologue(query)) == form


@pytest.mark.parametrize(
    "query",
    ["DELETE WHERE { ?s ?p ?o }", "INSERT DATA { <a> <b> <c> }", "DROP ALL", "LOAD <http://evil>"],
)
def test_updates_are_rejected(query):
    with pytest.raises(QueryError, match="Only read queries"):
        validate_read_query(query)


def test_syntax_errors_are_explained():
    with pytest.raises(QueryError, match="syntax error"):
        validate_read_query("SELECT WHERE {")


def test_prologue_does_not_redeclare_user_prefixes():
    q = with_prologue("PREFIX rc: <http://other/> SELECT * WHERE { ?s ?p ?o }")
    assert q.count("PREFIX rc:") == 1
    assert "PREFIX doc:" in q


# --- NER annotations ---------------------------------------------------------------
TEI = (
    '<p>— Le <name xml:id="E1" type="person" ref="http://purl.org/rcnum/patronyme/488">châtelain</name> '
    'dudit <name xml:id="E2" type="place" ref="http://unige.ch/rcnum/T295">Corraterie</name></p>'
    '<certainty target="#E1" locus="value" degree="0.94"/><certainty target="#E2" locus="value" degree="1.00"/>'
)


def test_parse_mentions_with_confidence():
    m = parse_mentions(TEI)
    assert [(x.surface, x.type, x.ref, x.confidence) for x in m] == [
        ("châtelain", "person", "http://purl.org/rcnum/patronyme/488", 0.94),
        ("Corraterie", "place", "http://unige.ch/rcnum/T295", 1.0),
    ]


# --- lexicon ----------------------------------------------------------------------
def test_person_forms():
    assert person_forms("GINDRON, Guy") == ["GINDRON, Guy", "Guy GINDRON"]
    assert person_forms("BOULAZ, n/a") == ["BOULAZ, n/a"]


def test_lexicon_matches_historical_spellings():
    lex = Lexicon.from_entries(
        [
            Entry("pat:1087", "surname", "GINDRON", "GINDRON"),
            Entry("pat:1087", "surname", "GINDRON", "GYNDRON"),
            Entry("pers:3187", "person", "GINDRON, Guy", "Guy GINDRON"),
            Entry("topo:T295", "place", "Corraterie", "Corracterie"),
        ]
    )
    hits = lex.search("Gyndron", kinds=("surname",))
    assert hits[0]["iri"] == "pat:1087" and hits[0]["score"] == 100
    assert lex.search("guy gindron")[0]["iri"] == "pers:3187"
    assert lex.search("Corracterie", kinds=("place",))[0]["label"] == "Corraterie"
    assert lex.search("Corracterie", kinds=("person",)) == []


# --- auth --------------------------------------------------------------------------
async def _call(app, path: str, headers: list) -> int:
    sent = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    await app({"type": "http", "path": path, "headers": headers}, receive, send)
    return sent[0]["status"]


async def test_bearer_auth():
    async def ok_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})

    app = BearerAuth(ok_app, "secret")
    assert await _call(app, "/mcp", []) == 401
    assert await _call(app, "/mcp", [(b"authorization", b"Bearer wrong")]) == 401
    assert await _call(app, "/mcp", [(b"authorization", b"Bearer secret")]) == 200
    assert await _call(app, "/health", []) == 200


def test_persons_in_text_prefers_precision():
    from rcnum_graphrag.mcp_server.lexicon import Entry, Lexicon

    P = "http://purl.org/rcnum/personne/"
    lex = Lexicon.from_entries([
        Entry(P + "3187", "person", "GINDRON, Guy", "GINDRON, Guy"),
        Entry(P + "3187", "person", "GINDRON, Guy", "Guy GINDRON"),
        Entry(P + "9", "person", "BOSCO (DE), Jean", "Jean BOSCO (DE)"),
        Entry(P + "11", "person", "ARSENAZ (D’), Pierre", "Pierre ARSENAZ (D’)"),
        Entry(P + "10", "person", "BONIVARDET, Guy", "Guy BONIVARDET"),
        Entry(P + "13", "person", "CHAPUIS, Étienne", "Étienne CHAPUIS"),
        Entry("http://purl.org/rcnum/patronyme/12", "surname", "BONIVARDOT", "BONIVARDOT"),
        Entry("http://purl.org/rcnum/patronyme/1087", "surname", "GINDRON", "GINDRON"),
        Entry("http://purl.org/rcnum/patronyme/5", "surname", "GENEVE", "GENEVE"),
        Entry("http://unige.ch/rcnum/T1", "place", "Genève", "Genève"),
    ])  # fmt: skip
    labels = lambda q: [p["label"] for p in lex.persons_in_text(q)["persons"]]
    assert labels("que demande guy gindron ?") == ["GINDRON, Guy"]
    assert labels("Que fait Guy Guindron ?") == ["GINDRON, Guy"]
    assert labels("Que fait Jean de Bosco ?") == ["BOSCO (DE), Jean"]
    assert labels("Que décide le Conseil au sujet d'Étienne Chapuis ?") == ["CHAPUIS, Étienne"]  # elision before a name
    assert labels("Qui est Pierre d’Arsenaz ?") == ["ARSENAZ (D’), Pierre"]  # particle form of the index
    assert labels("Qui sont les filles de Guy Bonivardot ?") == []  # a known other surname, not 'Bonivardet'
    found = lex.persons_in_text("Que demande Gindron à Genève ?")
    assert found["persons"] == [] and [s["label"] for s in found["surnames"]] == ["GINDRON"]  # Genève is a place


def test_relation_types_are_neo4j_style():
    from rcnum_graphrag.mcp_server.server import _display_name, _relation_type

    rc = "http://purl.org/rcnum/onto/rc#"
    assert _relation_type(rc + "sa_femme") == ("SA_FEMME", False)
    assert _relation_type(rc + "AMBIGU__son_2nd mari") == ("SON_2ND_MARI", True)
    assert _display_name("GINDRON, Guy") == "Guy GINDRON" and _display_name("GINDRON") == "GINDRON"
