"""Answer cache: the same first question gets the same answer without calling the model again.

Only questions that open a conversation are cached (a follow-up depends on its history), and only answers
grounded in the registers (`final` with grounded = true and stop_reason end_turn): errors, refusals and
cut-off answers are always recomputed. The whole event stream is stored and replayed, so the interface shows
the same steps, sources and person graph.

The key covers everything that changes an answer: the normalised question, the model and its settings, the
system prompt, the package version (tool descriptions) and the knowledge-graph release. A new data release
or prompt therefore starts from an empty cache, without any purge.

SQLite, one file (on the host's data volume, so it survives redeploys). Small synchronous operations, called
from the event loop: a lookup is a primary-key read.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import time
import unicodedata
from pathlib import Path

from .. import __version__
from .config import Settings
from .prompts import SYSTEM_PROMPT

log = logging.getLogger("rcnum.agent")


def normalise(question: str) -> str:
    """Case, spacing, Unicode form and final punctuation do not change the question; accents do."""
    text = unicodedata.normalize("NFC", question).casefold()
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"[\s?!.…]+$", "", text)


def cache_key(question: str, settings: Settings, language: str | None = None) -> str:
    parts = {
        "q": normalise(question),
        "lang": language or "",
        "model": settings.model,
        "effort": settings.effort,
        "thinking": settings.thinking_budget,
        "kg": settings.kg_release,
        "version": __version__,
        "prompt": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def cacheable(final: dict) -> bool:
    return final.get("type") == "final" and bool(final.get("grounded")) and final.get("stop_reason") == "end_turn"


class AnswerCache:
    def __init__(self, path: str, ttl_hours: int, max_entries: int) -> None:
        self.ttl = ttl_hours * 3600
        self.max_entries = max_entries
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, created REAL, events TEXT)")

    @classmethod
    def from_settings(cls, settings: Settings) -> AnswerCache | None:
        if not settings.answer_cache_path:
            return None
        try:
            return cls(settings.answer_cache_path, settings.answer_cache_ttl_hours, settings.answer_cache_max_entries)
        except (OSError, sqlite3.Error):  # unwritable volume: answer without a cache rather than not at all
            log.exception("answer cache disabled: cannot open %s", settings.answer_cache_path)
            return None

    def get(self, key: str) -> list[dict] | None:
        try:
            row = self._db.execute("SELECT created, events FROM answers WHERE key = ?", (key,)).fetchone()
        except sqlite3.Error:
            log.exception("answer cache read failed")
            return None
        if row is None or time.time() - row[0] > self.ttl:
            return None
        return json.loads(row[1])

    def put(self, key: str, events: list[dict]) -> None:
        try:
            self._db.execute(
                "INSERT OR REPLACE INTO answers VALUES (?, ?, ?)",
                (key, time.time(), json.dumps(events, ensure_ascii=False, default=str)),
            )
            self._db.execute("DELETE FROM answers WHERE created < ?", (time.time() - self.ttl,))
            self._db.execute(
                "DELETE FROM answers WHERE key NOT IN (SELECT key FROM answers ORDER BY created DESC LIMIT ?)",
                (self.max_entries,),
            )
        except sqlite3.Error:
            log.exception("answer cache write failed")

    def close(self) -> None:
        self._db.close()
