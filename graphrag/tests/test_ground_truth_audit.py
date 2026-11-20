"""The evaluation set must not leak into the system.

The real evaluation files live outside the repository. Point the test at them with
RCNUM_GROUND_TRUTH (paths separated by ':'), e.g.

    RCNUM_GROUND_TRUTH=../eval/ground_truth.jsonl:../eval/ground_truth.txt pytest tests/test_ground_truth_audit.py

The mechanics of the audit are tested on a synthetic set, always.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "audit_ground_truth.py"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--corpus", "/nonexistent",
                           "--exclude", "tests/test_ground_truth_audit.py"], check=False,
                          capture_output=True, text=True, cwd=ROOT)  # fmt: skip


def test_audit_detects_a_planted_question(tmp_path):
    canary = "Combien de chèvres le guet de la porte de Cornavin compte-t-il le premier avril ?"
    gt = tmp_path / "gt.jsonl"
    gt.write_text(json.dumps({"question": canary, "reference": "fol. 1 : (Guet) — Rien de tel."}) + "\n")
    planted = ROOT / "src" / "rcnum_graphrag" / "_audit_canary.py"
    planted.write_text(f"EXAMPLE = {canary!r}\n")
    try:
        result = run(str(gt))
    finally:
        planted.unlink()
    assert result.returncode == 1 and "_audit_canary.py" in result.stdout, result.stdout
    assert run(str(gt)).returncode == 0  # and the tree itself is clean for this set


@pytest.mark.skipif(not os.environ.get("RCNUM_GROUND_TRUTH"), reason="RCNUM_GROUND_TRUTH not set")
def test_real_evaluation_set_does_not_leak():
    files = os.environ["RCNUM_GROUND_TRUTH"].split(os.pathsep)
    endpoint = os.environ.get("RCNUM_SPARQL_ENDPOINT")
    args = [*files, *(["--endpoint", endpoint] if endpoint else [])]
    result = subprocess.run([sys.executable, str(SCRIPT), *args], check=False, capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0, result.stdout
