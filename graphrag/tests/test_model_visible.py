"""Everything the model reads, frozen in tests/snapshots/model_visible.txt.

The agent loads its tool definitions from the MCP server, so editing a docstring in
mcp_server/server.py silently changes the prompt: the model's behaviour, the prompt cache, and
possibly the evaluation hygiene. This test turns any such change into a reviewable diff.

After an intended change:  make snapshot   (or UPDATE_SNAPSHOTS=1 pytest tests/test_model_visible.py)
then review the diff, run `make audit-gt`, and commit the snapshot with the change.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from rcnum_graphrag.agent import prompts
from rcnum_graphrag.agent.config import Settings
from rcnum_graphrag.agent.tools import open_toolbox

SNAPSHOT = Path(__file__).parent / "snapshots" / "model_visible.txt"


async def render() -> str:
    async with open_toolbox(Settings(mcp_url=None)) as toolbox:  # in-process server: no network needed
        definitions = toolbox.definitions
    parts = [
        "# System prompt", prompts.SYSTEM_PROMPT.strip(),
        "# Step limit notice", prompts.STEP_LIMIT_NOTICE,
        "# Context limit notice", prompts.CONTEXT_LIMIT_NOTICE,
    ]  # fmt: skip
    for d in definitions:
        parts += [f"# Tool {d['name']}", d["description"].strip(),
                  json.dumps(d["input_schema"], ensure_ascii=False, indent=1, sort_keys=True)]  # fmt: skip
    return "\n\n".join(parts) + "\n"


async def test_model_visible_text_matches_snapshot():
    current = await render()
    if os.environ.get("UPDATE_SNAPSHOTS") or not SNAPSHOT.exists():
        SNAPSHOT.write_text(current, encoding="utf-8")
    assert current == SNAPSHOT.read_text(encoding="utf-8"), (
        "What the model reads changed (prompt or tool descriptions). If intended: `make snapshot`, review the "
        "diff, run `make audit-gt`, commit the snapshot."
    )
