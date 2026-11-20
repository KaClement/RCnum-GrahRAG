"""Thresholds, reports and the GitHub job summary shared by the evaluations."""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
THRESHOLDS = ROOT / "evals" / "thresholds.json"
OUT_DIR = ROOT / "build" / "evals"


def thresholds(section: str) -> dict[str, dict[str, float]]:
    return json.loads(THRESHOLDS.read_text(encoding="utf-8")).get(section, {})


def check(metrics: dict[str, dict[str, float]], limits: dict[str, dict[str, float]]) -> list[str]:
    """Failures: metrics below their minimum (or above their maximum for keys starting with 'max_')."""
    failures = []
    for group, rules in limits.items():
        for key, limit in rules.items():
            name = key.removeprefix("max_")
            value = metrics.get(group, {}).get(name)
            if value is None:
                failures.append(f"{group}.{name}: missing")
            elif key.startswith("max_") and value > limit:
                failures.append(f"{group}.{name} = {value:.4g} > {limit}")
            elif not key.startswith("max_") and value < limit:
                failures.append(f"{group}.{name} = {value:.4g} < {limit}")
    return failures


def write(name: str, report: dict, table: str) -> None:
    """build/evals/<name>.json, the table on stdout and in the GitHub job summary."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(table)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(table + "\n")


def markdown(title: str, metrics: dict[str, dict[str, float]], failures: list[str]) -> str:
    columns = sorted({k for m in metrics.values() for k in m})
    lines = [f"### {title}", "", "| | " + " | ".join(columns) + " |", "|---" * (len(columns) + 1) + "|"]
    for group, m in metrics.items():
        cells = [f"{m[c]:.3g}" if c in m else "" for c in columns]
        lines.append(f"| {group} | " + " | ".join(cells) + " |")
    lines += ["", "**Below threshold:** " + "; ".join(failures) if failures else "All thresholds met."]
    return "\n".join(lines)
