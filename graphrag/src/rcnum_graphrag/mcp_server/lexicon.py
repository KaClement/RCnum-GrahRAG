"""In-memory entity lexicon for fuzzy entity linking over historical spellings.

Built once from the graph (persons, surnames + variants, places + historical
toponyms) and refreshed when the served release changes. ~25k forms: matching
in Python with rapidfuzz is faster and far more tolerant than SPARQL regexes.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass

from rapidfuzz import fuzz, process

from .sparql import SparqlClient, fold

KINDS = ("person", "surname", "place")

# Elisions are separate tokens: "d'Étienne Chapuis" -> d' | Étienne | Chapuis ; "aujourd'hui" -> aujourd | hui.
_TOKEN = re.compile(r"[^\W\d_]{1,2}['’](?=[^\W\d_])|[^\W\d_][\w-]*")
_PARTICLES = {"de", "du", "des", "d'", "la", "le", "dit", "dite"}
# Capitalised words that are never persons on their own: question words, articles, forms of
# address. Kept purely grammatical (no institutions or place names); places are excluded through
# the place forms of the lexicon instead.
_NOT_NAMES = {
    "qui", "que", "quel", "quelle", "quels", "quelles", "quand", "pourquoi", "comment", "combien", "ou", "où",
    "le", "la", "les", "un", "une", "des", "en", "dans", "est", "sont", "a", "au", "aux", "et", "de", "du",
    "messieurs", "monsieur", "madame", "seigneur", "seigneurs", "rc",
    # common nouns of the corpus that are also surnames in the index (checked against the data)
    "conseil", "maitre", "maître",
}  # fmt: skip

_FORMS_QUERY = """
SELECT ?iri ?kind ?label ?form WHERE {
  {
    ?iri a rc:Patronyme ; rdfs:label ?label . BIND("surname" AS ?kind)
    { ?iri rdfs:label ?form } UNION { ?iri rc:variante ?form }
  } UNION {
    ?iri a rc:Personne ; rdfs:label ?label ; rdfs:label ?form . BIND("person" AS ?kind)
  } UNION {
    ?iri a topo:Entite_Geographique ; rdfs:label ?label . BIND("place" AS ?kind)
    { ?iri rdfs:label ?form } UNION { ?iri topo:nom_actuel ?form } UNION { ?iri topo:rc_toponyme ?form }
  }
}"""

RELEASE_QUERY = """
SELECT ?id WHERE { GRAPH graph:meta { ?r <http://purl.org/dc/terms/identifier> ?id ;
                                         <http://www.w3.org/ns/prov#generatedAtTime> ?t } }"""


_PARTICLE_SUFFIX = re.compile(r"^(.+?) ([^\s(]+) \((de|du|des|la|le|d'|d’)\)$")


def _particle_forms(folded: str) -> list[str]:
    """'jean bard (de)' -> ['jean de bard', 'jean bard']; "ami arsenaz (d')" -> ["ami d' arsenaz", 'ami arsenaz'].

    The particle form is spaced the way questions are tokenised; the bare form covers names
    written without their particle.
    """
    m = _PARTICLE_SUFFIX.match(folded)
    if not m:
        return []
    given, surname, particle = m.groups()
    return [f"{given} {particle.replace('’', chr(39))} {surname}", f"{given} {surname}"]


@dataclass(frozen=True)
class Entry:
    iri: str
    kind: str
    label: str
    form: str


def person_forms(label: str) -> list[str]:
    """'GINDRON, Guy' -> also 'Guy GINDRON' (how names appear in questions)."""
    surname, sep, given = label.partition(",")
    forms = [label]
    if sep and given.strip() and given.strip().lower() != "n/a":
        forms.append(f"{given.strip()} {surname.strip()}")
    return forms


class Lexicon:
    def __init__(self, client: SparqlClient, check_every: float = 300.0) -> None:
        self._client = client
        self._check_every = check_every
        self._lock = asyncio.Lock()
        self._entries: list[Entry] = []
        self._folded: list[str] = []
        self.release: str | None = None
        self._checked_at = 0.0

    @classmethod
    def from_entries(cls, entries: list[Entry]) -> Lexicon:
        """Offline construction (tests)."""
        lex = cls(client=None, check_every=float("inf"))  # type: ignore[arg-type]
        lex._set(entries)
        lex._checked_at = float("inf")
        return lex

    def _set(self, entries: list[Entry]) -> None:
        self._entries = entries
        self._folded = [fold(e.form) for e in entries]
        self._persons_by_form: dict[str, set[str]] = {}
        self._surnames_by_form: dict[str, set[str]] = {}
        self._place_forms: set[str] = set()
        self._labels = {e.iri: e.label for e in entries}
        for entry, folded in zip(entries, self._folded, strict=True):
            if entry.kind == "person" and "," not in folded:  # 'guy gindron' (questions don't say 'gindron, guy')
                for form in {folded, *_particle_forms(folded)}:
                    self._persons_by_form.setdefault(form, set()).add(entry.iri)
            elif entry.kind == "surname":
                self._surnames_by_form.setdefault(folded, set()).add(entry.iri)
            elif entry.kind == "place":
                self._place_forms.add(folded)

    async def ensure_loaded(self) -> None:
        if time.monotonic() - self._checked_at < self._check_every and self._entries:
            return
        async with self._lock:
            if time.monotonic() - self._checked_at < self._check_every and self._entries:
                return
            rows = await self._client.rows(RELEASE_QUERY)
            release = rows[0]["id"] if rows else None
            if release != self.release or not self._entries:
                entries = []
                for row in await self._client.rows(_FORMS_QUERY):
                    forms = person_forms(row["form"]) if row["kind"] == "person" else [row["form"]]
                    entries += [Entry(row["iri"], row["kind"], row["label"], f) for f in forms if f.strip()]
                self._set(sorted(set(entries), key=lambda e: (e.iri, e.form)))
                self.release = release
            self._checked_at = time.monotonic()

    def search(self, text: str, kinds: tuple[str, ...] = KINDS, limit: int = 10, min_score: float = 70) -> list[dict]:
        query = fold(text)
        if not query:
            return []
        allowed = [i for i, e in enumerate(self._entries) if e.kind in kinds]
        choices = {i: self._folded[i] for i in allowed}
        hits = process.extract(query, choices, scorer=fuzz.WRatio, limit=limit * 8, score_cutoff=min_score)
        best: dict[str, dict] = {}
        for form, score, idx in hits:
            entry = self._entries[idx]
            exact = form == query
            current = best.get(entry.iri)
            if current is None or score > current["score"]:
                best[entry.iri] = {
                    "iri": entry.iri,
                    "kind": entry.kind,
                    "label": entry.label,
                    "matched_form": entry.form,
                    "score": round(100.0 if exact else score, 1),
                }
        return sorted(best.values(), key=lambda r: (-r["score"], r["label"]))[:limit]

    def persons_in_text(self, text: str, max_persons: int = 3) -> dict:
        """Persons named in free text (a question), favouring precision over recall.

        1. exact full names ('Guy Gindron', any case and accents), 2 to 4 words;
        2. capitalised multi-word names with a spelling variant ('Guyot Gindron'), fuzzy >= 92,
           and one word must be the surname or a close variant that is not itself another surname;
        3. a capitalised surname alone ('Gindron'), returned as a surname: the caller decides
           whether its individuals are few enough to show.
        """
        words = [(m.group(), fold(m.group()), m.group()[0].isupper()) for m in _TOKEN.finditer(text)]
        used = [False] * len(words)
        persons: dict[str, dict] = {}
        for n in (4, 3, 2):
            for i in range(len(words) - n + 1):
                if any(used[i : i + n]):
                    continue
                key = " ".join(w[1] for w in words[i : i + n])
                for iri in sorted(self._persons_by_form.get(key, ())):
                    persons.setdefault(iri, {"iri": iri, "label": self._labels[iri], "matched": key, "how": "exact"})
                if key in self._persons_by_form:
                    used[i : i + n] = [True] * n
        for span, idx in self._capitalised_spans(words, used, min_words=2):
            span_folded = [words[i][1] for i in idx]
            for hit in self.search(span, ("person",), limit=3, min_score=92):
                surname = fold(hit["label"].partition(",")[0])
                # a spelling variant of the surname, not another known surname ('Fournier' is not 'Tournier')
                if any(
                    w == surname or (fuzz.ratio(surname, w) >= 90 and w not in self._surnames_by_form)
                    for w in span_folded
                ):
                    persons.setdefault(hit["iri"], {**{k: hit[k] for k in ("iri", "label")}, "matched": span,
                                                    "how": "fuzzy"})  # fmt: skip
                    for i in idx:
                        used[i] = True
                    break
        surnames: dict[str, dict] = {}
        for span, idx in self._capitalised_spans(words, used, min_words=1):
            if len(idx) != 1:
                continue
            key = words[idx[0]][1]
            if key in self._place_forms:
                continue
            for iri in sorted(self._surnames_by_form.get(key, ())):
                surnames.setdefault(iri, {"iri": iri, "label": self._labels[iri], "matched": span})
        return {"persons": list(persons.values())[:max_persons], "surnames": list(surnames.values())[:max_persons]}

    @staticmethod
    def _capitalised_spans(words: list[tuple[str, str, bool]], used: list[bool], min_words: int):
        """Runs of capitalised words (particles allowed inside), skipping question words."""
        i = 0
        while i < len(words):
            if used[i] or not words[i][2] or words[i][1] in _NOT_NAMES:
                i += 1
                continue
            idx = [i]
            j = i + 1
            while j < len(words) and not used[j]:
                if (
                    words[j][2]
                    and words[j][1] not in _NOT_NAMES
                    or words[j][1] in _PARTICLES
                    and j + 1 < len(words)
                    and words[j + 1][2]
                ):
                    idx.append(j)
                else:
                    break
                j += 1
            while idx and words[idx[-1]][1] in _PARTICLES:
                idx.pop()
            content = [k for k in idx if words[k][1] not in _PARTICLES]
            if len(content) >= min_words:
                yield " ".join(words[k][0] for k in idx), content
            i = j

    def __len__(self) -> int:
        return len(self._entries)
