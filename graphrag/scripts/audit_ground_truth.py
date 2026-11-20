#!/usr/bin/env python3
"""Check that the evaluation set (questions + reference answers) has not leaked into the system.

The evaluation files stay OUTSIDE this repository and are passed on the command line. Nothing
derived from them (not even hashes: the corpus is public, so hashes of its passages could be
matched) is ever stored here.

    python scripts/audit_ground_truth.py ../path/ground_truth.jsonl ../path/ground_truth.txt \
        [--endpoint http://localhost:3030/rcnum/sparql]

Checks, over everything that is not the corpus (code, prompts, tool descriptions, tests,
front end, docs, config):

  FAIL  text      any 6-word sequence of a question or a reference answer (accents, case and
                  punctuation ignored), except the boilerplate of the minutes: sequences found in
                  more than BOILERPLATE_MAX corpus statements ("et, sur ce, il a été ordonné que")
  FAIL  answers   with --endpoint: the objet IRIs, folios and citations ("RC 40, f. 95") of the
                  register entries that hold the reference answers
  FAIL  devset    with --endpoint: the development set generated from the graph for CI
                  (rcnum_graphrag/evals/devset.py) touches an answer entry or shares question text
  WARN  names     proper names from the evaluation set in what the model reads (system prompt,
                  tool descriptions, schema guide); common first names are listed in ALLOWED_NAMES

The corpus (data/landing, build/) is expected to contain the answers: it is the knowledge source.
Exit status 1 when a FAIL is found.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"landing", "build", "dist", "node_modules", ".venv", ".git", "__pycache__", ".pytest_cache", ".ruff_cache"}
TEXT_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".json", ".md", ".yml", ".yaml", ".toml", ".ttl", ".html", ".css",
                 ".conf", ".txt", ".example", ""}  # fmt: skip
# Files whose text the model reads at run time.
MODEL_VISIBLE = ["src/rcnum_graphrag/agent/prompts.py", "src/rcnum_graphrag/mcp_server/schema.py",
                 "src/rcnum_graphrag/mcp_server/server.py"]  # fmt: skip
# Common first names and generic words: present in the evaluation set, but carry no answer.
ALLOWED_NAMES = {"jean", "pierre", "claude", "guillaume", "francois", "jacques", "ami", "conseil", "geneve",
                 "dieu", "ville", "seigneur", "seigneurs", "monsieur", "messieurs",
                 # function words that only occur capitalised (sentence start) in the evaluation texts
                 "quel", "quelle", "quels", "quelles", "lequel", "laquelle", "lesquels", "ledit", "ladite",
                 "lesdits", "lesdites"}  # fmt: skip
SHINGLE = 6
BOILERPLATE_MAX = 3


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.replace("’", "'"))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def shingles(tokens: list[str]) -> set[str]:
    return {" ".join(tokens[i : i + SHINGLE]) for i in range(len(tokens) - SHINGLE + 1)}


def load_items(paths: list[Path]) -> list[dict]:
    items: dict[str, str] = {}
    for path in paths:
        if path.suffix == ".jsonl":
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        elif path.suffix == ".json":
            rows = json.loads(path.read_text(encoding="utf-8"))
        else:  # "# question" line followed by the reference
            blocks = re.findall(
                r"^#\s*(.+?)\n(.*?)(?=^#|\Z)", path.read_text(encoding="utf-8"), re.DOTALL | re.MULTILINE
            )
            rows = [{"question": q, "reference": r} for q, r in blocks]
        for row in rows:
            question = (row.get("question") or row.get("inputs", {}).get("question", "")).strip()
            reference = (row.get("reference") or row.get("outputs", {}).get("reference", "")).strip()
            if question:
                items.setdefault(question, reference)
    return [{"question": q, "reference": r} for q, r in items.items()]


def boilerplate(candidates: set[str], corpus: Path) -> set[str]:
    """Candidate shingles that occur in more than BOILERPLATE_MAX statements of the corpus release."""
    import gzip

    counts = dict.fromkeys(candidates, 0)
    with gzip.open(corpus, "rt", encoding="utf-8") as fh:
        for line in fh:
            for sh in shingles(words(line)) & candidates:
                counts[sh] += 1
    return {sh for sh, n in counts.items() if n > BOILERPLATE_MAX}


def system_files(exclude: set[str]) -> list[Path]:
    out = []
    for path in ROOT.rglob("*"):
        relevant = path.is_file() and path.suffix in TEXT_SUFFIXES and path.name != "package-lock.json"
        rel = path.relative_to(ROOT)
        if relevant and not (set(rel.parts) & SKIP_DIRS) and rel.as_posix() not in exclude:
            out.append(path)
    return out


def answer_markers(items: list[dict], endpoint: str) -> dict[str, int]:
    """Objet IRIs, folios and citations of the register entries holding each reference answer."""
    import httpx

    prefix = "PREFIX rc: <http://purl.org/rcnum/onto/rc#>\n"
    markers: dict[str, int] = {}
    for i, item in enumerate(items):
        body = item["reference"].split("—", 1)[-1]
        tokens = re.findall(r"\S+", body)
        votes: dict[str, int] = {}
        for k in range(0, max(1, len(tokens) - 5), max(1, len(tokens) // 4)):
            probe = " ".join(tokens[k : k + 5]).strip(" ,.;:()«»")
            literal = json.dumps(probe, ensure_ascii=False)
            query = (prefix + "SELECT DISTINCT ?o ?f WHERE { ?o a rc:Objet ; rc:texte ?t . ?t rc:contenu ?x . "
                     f"FILTER(CONTAINS(?x, {literal})) OPTIONAL {{ ?o rc:folio_debut ?f }} }} LIMIT 5")  # fmt: skip
            response = httpx.post(
                endpoint, data={"query": query}, headers={"Accept": "application/sparql-results+json"}
            )
            for b in response.json()["results"]["bindings"]:
                key = (b["o"]["value"], b.get("f", {}).get("value"))
                votes[key] = votes.get(key, 0) + 1
        if not votes:
            continue
        best = max(votes.values())
        for (objet, folio), v in votes.items():
            if v == best:
                markers["doc:" + objet.rsplit("/", 1)[-1]] = i
                if folio:
                    markers[folio] = i
                    register, _, page = folio.partition("_f")
                    markers[f"RC {register}, f. {page}"] = i
    return markers


def audit_devset(endpoint: str, markers: dict[str, int], q_sh: dict, r_sh: dict) -> int:
    """The CI development set is generated from the graph (rcnum_graphrag/evals/devset.py): it must not
    touch an entry holding a reference answer, nor share text with the evaluation questions."""
    from rcnum_graphrag.evals.devset import DEVSET_SEED, generate

    failures = 0
    for item in generate(endpoint):
        for value in filter(None, (item.objet, item.expected)):
            if value in markers:
                failures += 1
                print(f"FAIL devset   {item.id}: '{value}' holds the answer to item {markers[value]}")
        text = " ".join(filter(None, [item.question, *map(str, item.arguments.values())]))
        for kind, table in (("question", q_sh), ("reference answer", r_sh)):
            hit = sorted({table[s] for s in shingles(words(text)) & table.keys()})
            if hit:
                failures += 1
                print(f"FAIL devset   {item.id}: shares 6-word sequences with {kind}(s) {hit}")
    if failures:
        print(f"  -> change DEVSET_SEED (now {DEVSET_SEED}) in src/rcnum_graphrag/evals/devset.py and re-run")
    else:
        print("devset: generated development set is disjoint from the evaluation set")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path, help="evaluation files (.jsonl, .json, or '# question' .txt)")
    parser.add_argument("--endpoint", help="SPARQL endpoint, to also look for the answers' identifiers")
    latest = ROOT / "build" / "releases" / "LATEST"
    default_corpus = ROOT / "build" / "releases" / latest.read_text().strip() / "kg.nq.gz" if latest.exists() else None
    parser.add_argument("--exclude", action="append", default=[], help="repo-relative file to skip")
    parser.add_argument("--corpus", type=Path, default=default_corpus, help="release kg.nq.gz (boilerplate filter)")
    args = parser.parse_args()

    items = load_items(args.files)
    print(f"{len(items)} evaluation items")
    q_sh = {s: i for i, it in enumerate(items) for s in shingles(words(it["question"]))}
    r_sh = {s: i for i, it in enumerate(items) for s in shingles(words(it["reference"]))}
    if args.corpus and args.corpus.exists():
        common = boilerplate(set(q_sh) | set(r_sh), args.corpus)
        q_sh = {k: v for k, v in q_sh.items() if k not in common}
        r_sh = {k: v for k, v in r_sh.items() if k not in common}
        print(f"{len(common)} boilerplate sequence(s) ignored (in > {BOILERPLATE_MAX} corpus statements)")
    else:
        print("no corpus release found: boilerplate not filtered")
    markers = answer_markers(items, args.endpoint) if args.endpoint else {}
    marker_re = re.compile("|".join(re.escape(m) for m in sorted(markers, key=len, reverse=True))) if markers else None
    # proper names: capitalised words that the evaluation texts never write in lower case
    all_text = " ".join(it["question"] + " " + it["reference"] for it in items)
    lowercase = {fold(w) for w in re.findall(r"\b[a-zà-ÿ][a-zà-ÿ'’-]{2,}", all_text)}
    names = {fold(w) for w in re.findall(r"\b[A-ZÀ-Ý][a-zà-ÿ'’-]{2,}", all_text)} - lowercase - ALLOWED_NAMES

    failures = warnings = 0
    for path in system_files(set(args.exclude)):
        rel = path.relative_to(ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        sh = shingles(words(text))
        for kind, table in (("question", q_sh), ("reference answer", r_sh)):
            hit = sorted({table[s] for s in sh & table.keys()})
            if hit:
                failures += 1
                print(f"FAIL text     {rel}: shares 6-word sequences with {kind}(s) {hit}")
        if marker_re:
            for n, line in enumerate(text.splitlines(), 1):
                for m in marker_re.finditer(line):
                    nxt = line[m.end() : m.end() + 1]
                    if not (nxt.isalnum() or nxt in "v°_-"):  # '40_f95' is not '40_f95v°'
                        failures += 1
                        print(f"FAIL answers  {rel}:{n}: '{m.group()}' locates the answer to item {markers[m.group()]}")
        if rel in MODEL_VISIBLE:
            found = sorted(names & set(words(text)))
            if found:
                warnings += 1
                print(f"WARN names    {rel}: evaluation names in model-visible text: {found}")
    if args.endpoint:
        failures += audit_devset(args.endpoint, markers, q_sh, r_sh)
    print(f"{failures} failure(s), {warnings} warning(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
