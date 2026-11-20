"""`rcnum-kg` command line: lock, check, build, verify."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .manifest import Manifest, ManifestError

DEFAULT_MANIFEST = Path("data/manifest.yaml")
DEFAULT_SHAPES = Path("kg/shapes/rcnum.shacl.ttl")
DEFAULT_OUT = Path("build/releases")


def _cmd_lock(args) -> int:
    manifest = Manifest.load(args.manifest)
    old = manifest.read_lock() if manifest.lock_path.exists() else {}
    new = manifest.write_lock()
    added, removed = set(new) - set(old), set(old) - set(new)
    changed = {p for p in set(new) & set(old) if new[p] != old[p]}
    for label, paths in (("added", added), ("changed", changed), ("removed", removed)):
        for p in sorted(paths):
            print(f"  {label:<8} {p}")
    print(f"Wrote {manifest.lock_path} ({len(new)} files)")
    return 0


def _cmd_check(args) -> int:
    manifest = Manifest.load(args.manifest)
    manifest.check_landing()
    print(f"OK: {len(manifest.sources)} sources and {len(manifest.excluded)} exclusions match the landing zone")
    return 0


def _cmd_build(args) -> int:
    from .release import build

    result = build(args.manifest, args.shapes, args.out, skip_shacl=args.skip_shacl)
    counts = {s: sum(1 for f in result.findings if f.severity == s) for s in ("error", "warning", "info")}
    print()
    for f in result.findings:
        if f.severity != "info":
            print(
                f"  [{f.severity.upper():7}] {f.code} x{f.count}{' (' + f.graph + ')' if f.graph else ''}: {f.message}"
            )
    print(
        f"\nRelease {result.release_id}: {'PASSED' if result.passed else 'FAILED'} "
        f"({counts['error']} errors, {counts['warning']} warnings, {counts['info']} info)"
    )
    print(f"Report: {result.directory / 'report.md'}")
    return 0 if result.passed else 1


def _cmd_verify(args) -> int:
    from .verify import verify

    release_id = args.release or (args.out / "LATEST").read_text().strip()
    problems = verify(args.endpoint, args.out / release_id, wait=args.wait)
    for p in problems:
        print(f"  FAIL {p}")
    print(f"{'OK' if not problems else 'FAILED'}: {args.endpoint} vs release {release_id}")
    return 0 if not problems else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rcnum-kg", description="RCnum knowledge-graph ingestion pipeline")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="releases directory")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("lock", help="record checksums of the landing zone").set_defaults(func=_cmd_lock)
    sub.add_parser("check", help="verify landing zone = manifest = lock").set_defaults(func=_cmd_check)

    p_build = sub.add_parser("build", help="normalise, validate and write a release")
    p_build.add_argument("--shapes", type=Path, default=DEFAULT_SHAPES)
    p_build.add_argument("--skip-shacl", action="store_true")
    p_build.set_defaults(func=_cmd_build)

    p_verify = sub.add_parser("verify", help="check a running endpoint serves a release")
    p_verify.add_argument("--endpoint", default="http://localhost:3030/rcnum/sparql")
    p_verify.add_argument("--release", help="release id (default: LATEST)")
    p_verify.add_argument("--wait", type=float, default=0, help="seconds to wait for the endpoint")
    p_verify.set_defaults(func=_cmd_verify)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ManifestError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
