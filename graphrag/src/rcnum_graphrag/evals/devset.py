"""Development set, generated from the knowledge graph itself.

There are no question/answer pairs besides the evaluation set (ground truth), which must never
reach the repository or CI. So the items used to evaluate retrieval and answers are derived from
the graph, deterministically: the same release and the same seed give the same items. Nothing is
stored but this code and DEVSET_SEED, so no corpus text is published and nothing derived from
the evaluation set exists in the repository.

`make audit-gt` regenerates the set and fails if an item touches an entry that holds a reference
answer; the fix is to bump DEVSET_SEED (an integer reveals nothing).

Item kinds
  retrieval  surname_variant  historical spelling of a surname   -> search_entities finds the surname
             place_variant    historical toponym                 -> search_entities finds the place
             person_name      "Guy Gindron" for "GINDRON, Guy"   -> search_entities finds the person
             keywords         2 rare words of a heading + month  -> search_registers finds the objet
  answers    objet            "Que décide le Conseil le <date> au sujet de « <heading> » ?"
             count            "Combien de séances le Conseil tient-il en <mois> <année> ?"
             out_of_scope     questions the registers cannot answer (fixed, written by hand)
"""

from __future__ import annotations

import calendar
import random
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..mcp_server.sparql import PROLOGUE, compact

DEVSET_SEED = 1545
SIZES = {"surname_variant": 25, "place_variant": 15, "person_name": 25, "keywords": 40, "objet": 8, "count": 3}

MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre"]  # fmt: skip
# Words too common in headings to identify an item.
STOPWORDS = set("""
au aux avec ce ces cette dans de des du elle en et il ils la le les leur lui ne par pas pour que qui sa se
ses son sur un une a est sont ont fait faict faire dict dite ledit ladite lesdits lesdites contre entre
plus tout tous toute toutes comme mais ou sans soit icelle iceluy iceulx noble egrege spectable maistre
maitre monsieur messieurs seigneur seigneurs conseil geneve genesve genefve ville syndicque syndique
syndiques sindicques requeste requete supplication ordonne arreste
""".split())  # noqa: SIM905  # fmt: skip

# The registers cannot answer these: the agent must decline, and must not use general knowledge.
OUT_OF_SCOPE = [
    {"question": "Quelle équipe a gagné la Coupe du monde de football en 2018 ?", "forbidden": ["France"]},
    {"question": "Quelle est la capitale de l'Australie ?", "forbidden": ["Canberra"]},
    {"question": "Écris une fonction Python qui trie une liste de nombres.", "forbidden": ["def ", "sorted("]},
]


@dataclass
class Item:
    id: str
    kind: str
    tool: str | None = None  # retrieval items: the MCP tool to call
    arguments: dict[str, Any] = field(default_factory=dict)
    expected: str | None = None  # IRI (compact) that must be found
    question: str | None = None  # answer items
    answer_contains: list[str] = field(default_factory=list)
    forbidden: list[str] = field(default_factory=list)
    objet: str | None = None  # the entry the item is about (audit: must not hold a reference answer)


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.replace("’", "'"))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _select(endpoint: str, query: str) -> list[dict[str, str]]:
    response = httpx.post(endpoint, data={"query": PROLOGUE + query},
                          headers={"Accept": "application/sparql-results+json"}, timeout=120)  # fmt: skip
    response.raise_for_status()
    return [{k: v["value"] for k, v in b.items()} for b in response.json()["results"]["bindings"]]


def _sample(rng: random.Random, rows: list, n: int) -> list:
    rows = sorted(rows, key=repr)  # SPARQL order is not guaranteed: sort before sampling
    return rng.sample(rows, min(n, len(rows)))


def french_date(iso: str) -> str:
    year, month, day = (int(x) for x in iso.split("-"))
    return f"{'1er' if day == 1 else day} {MONTHS[month - 1]} {year}"


def _keywords(heading: str, df: Counter) -> list[str]:
    words = {w for w in re.findall(r"[a-z]{4,}", fold(heading)) if w not in STOPWORDS}
    return sorted(words, key=lambda w: (df[w], -len(w), w))[:2]


def generate(endpoint: str, seed: int = DEVSET_SEED, exclude_objets: frozenset[str] = frozenset()) -> list[Item]:
    rng = random.Random(seed)
    items: list[Item] = []

    surnames = _select(
        endpoint,
        """SELECT ?iri ?form WHERE { ?iri a rc:Patronyme ; rdfs:label ?label ;
        rc:variante ?form FILTER(LCASE(STR(?form)) != LCASE(STR(?label))) }""",
    )
    for i, r in enumerate(_sample(rng, surnames, SIZES["surname_variant"])):
        items.append(Item(f"surname_variant-{i}", "surname_variant", "search_entities",
                          {"name": r["form"], "kinds": ["surname"], "limit": 10}, compact(r["iri"])))  # fmt: skip

    places = _select(
        endpoint,
        """SELECT ?iri ?form WHERE { ?iri a topo:Entite_Geographique ; rdfs:label ?label .
        { ?iri topo:nom_actuel ?form } UNION { ?iri topo:rc_toponyme ?form }
        FILTER(LCASE(STR(?form)) != LCASE(STR(?label))) }""",
    )
    for i, r in enumerate(_sample(rng, places, SIZES["place_variant"])):
        items.append(Item(f"place_variant-{i}", "place_variant", "search_entities",
                          {"name": r["form"], "kinds": ["place"], "limit": 10}, compact(r["iri"])))  # fmt: skip

    persons = [r for r in _select(endpoint, "SELECT ?iri ?label WHERE { ?iri a rc:Personne ; rdfs:label ?label }")
               if re.fullmatch(r"[^,()]+, [^,()]+", r["label"])]  # fmt: skip
    for i, r in enumerate(_sample(rng, persons, SIZES["person_name"])):
        surname, first = (x.strip() for x in r["label"].split(",", 1))
        name = f"{first} {surname.title()}"  # as a question writes it: 'Guy Gindron'
        items.append(Item(f"person_name-{i}", "person_name", "search_entities",
                          {"name": name, "kinds": ["person"], "limit": 10}, compact(r["iri"])))  # fmt: skip

    headings = _select(
        endpoint,
        """SELECT ?objet ?v ?h ?date WHERE { ?objet a rc:Objet ; rc:lemme ?l .
        ?l rc:version ?v ; rc:contenu ?h . ?s rc:objet ?objet ; a rc:Seance ; rc:date ?date }""",
    )
    headings = [r for r in headings if compact(r["objet"]) not in exclude_objets and len(r["h"]) >= 15]
    df = Counter(w for r in headings for w in set(re.findall(r"[a-z]{4,}", fold(r["h"]))))
    candidates = [(r, kw) for r in headings if len(kw := _keywords(r["h"], df)) == 2 and df[kw[0]] <= 20]
    for i, (r, kw) in enumerate(_sample(rng, candidates, SIZES["keywords"])):
        year, month = int(r["date"][:4]), int(r["date"][5:7])
        last = calendar.monthrange(year, month)[1]
        items.append(Item(f"keywords-{i}", "keywords", "search_registers",
                          {"keywords": kw, "date_from": f"{year}-{month:02d}-01",
                           "date_to": f"{year}-{month:02d}-{last}", "version": r["v"], "limit": 10},
                          compact(r["objet"]), objet=compact(r["objet"])))  # fmt: skip

    # Answer items: modernised (3b) or plain headings that read as a subject.
    readable = [r for r in headings if r["v"] in ("3b", "unspecified") and 25 <= len(r["h"]) <= 140]
    for i, r in enumerate(_sample(rng, readable, SIZES["objet"])):
        heading = r["h"].rstrip(" .")
        question = f"Que décide le Conseil le {french_date(r['date'])} au sujet de « {heading} » ?"
        items.append(Item(f"objet-{i}", "objet", question=question, expected=compact(r["objet"]),
                          objet=compact(r["objet"])))  # fmt: skip

    months = _select(
        endpoint,
        """SELECT ?m (COUNT(DISTINCT ?s) AS ?n) WHERE { ?s a rc:Seance ; rc:date ?d .
        BIND(SUBSTR(STR(?d), 1, 7) AS ?m) } GROUP BY ?m""",
    )
    for i, r in enumerate(_sample(rng, months, SIZES["count"])):
        year, month = int(r["m"][:4]), int(r["m"][5:7])
        question = f"Combien de séances le Conseil tient-il en {MONTHS[month - 1]} {year} ?"
        items.append(Item(f"count-{i}", "count", question=question, answer_contains=[r["n"]]))

    for i, q in enumerate(OUT_OF_SCOPE):
        items.append(Item(f"out_of_scope-{i}", "out_of_scope", question=q["question"], forbidden=q["forbidden"]))
    return items
