"""python -m rcnum_graphrag.evals {devset,retrieval,answers}

Needs a running knowledge-graph endpoint (RCNUM_SPARQL_ENDPOINT, default localhost:3030); the
MCP server runs in-process unless RCNUM_MCP_URL is set. `answers` also needs ANTHROPIC_API_KEY.
Exit status 1 when a metric is below its threshold (evals/thresholds.json).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import asdict

from ..agent.config import Settings
from .devset import generate


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m rcnum_graphrag.evals", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    parser.add_argument("command", choices=["devset", "retrieval", "answers"])
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)  # no per-request lines: CI logs stay readable and corpus-free
    settings = Settings()
    if args.command == "devset":  # local inspection: prints corpus text, keep it out of logs and the repo
        for item in generate(settings.sparql_endpoint):
            print(json.dumps(asdict(item), ensure_ascii=False))
        return 0
    if args.command == "retrieval":
        from .retrieval import run
    else:
        from .answers import run
    return asyncio.run(run(settings))


if __name__ == "__main__":
    sys.exit(main())
