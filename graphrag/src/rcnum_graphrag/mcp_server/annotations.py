"""Parse the NER annotation layer (TEI fragments stored in rc:contenu_tag)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_NAME = re.compile(r"<name\b([^>]*)>(.*?)</name>", re.DOTALL)
_CERTAINTY = re.compile(r"<certainty\b([^>]*)/?>")
_ATTR = re.compile(r'([\w:]+)="([^"]*)"')
_TAG = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class Mention:
    surface: str
    type: str  # "person" | "place" | ...
    ref: str  # IRI of a patronyme (persons) or a toponym (places)
    confidence: float | None


def parse_mentions(tei: str) -> list[Mention]:
    """Entity mentions in one annotated text, in reading order."""
    certainty: dict[str, float] = {}
    for m in _CERTAINTY.finditer(tei):
        attrs = dict(_ATTR.findall(m.group(1)))
        target = attrs.get("target", "").lstrip("#")
        try:
            certainty[target] = float(attrs.get("degree", ""))
        except ValueError:
            continue
    mentions = []
    for m in _NAME.finditer(tei):
        attrs = dict(_ATTR.findall(m.group(1)))
        if "ref" not in attrs:
            continue
        mentions.append(
            Mention(
                surface=_TAG.sub("", m.group(2)).strip(),
                type=attrs.get("type", "unknown"),
                ref=attrs["ref"],
                confidence=certainty.get(attrs.get("xml:id", "")),
            )
        )
    return mentions
