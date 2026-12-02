"""Refresh the Grok Bot part of `skills-grok/skills.json` from the Git manifest.

Run: python3 multica-board/web/fixtures/write-skills-grok.py [--check] [--fixture PATH] [--manifest PATH]

Source: instructions-governance/grok-bots-manifest.json, read through the same
`grok_bot_skills()` that serves GET /api/skills. Only manifest-derived fields of
the existing `origin == "grok_bot"` items and the `grok_bot` entry of
`meta.sources` are rewritten (bot names, evidence, channel/evidence detail, source
detail). Workspace/inventory rows, other keys (e.g. runtime_evidence) and the
snapshot timestamps are kept. The manifest mtime is not copied, so reruns are
byte-stable. If the manifest's skill names differ from the fixture's, the script
stops: rows cannot be added or removed without a live /api/skills snapshot.

Exit codes: 0 ok / up to date; 1 `--check` found the fixture out of date;
2 refused (duplicate keys, name mismatch, summary or source inconsistent,
unreadable input). Nothing is written on 1 or 2.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "multica-board/backend"))
from multica_board.skill_grok_bots import grok_bot_skills  # noqa: E402

FIXTURE = Path(__file__).parent / "skills-grok/skills.json"


class Refused(Exception):
    pass


def refresh(document: dict, manifest: Path | None = None) -> dict:
    generated, source = grok_bot_skills(manifest)
    if source["state"] != "ok":
        raise Refused(f"manifest unavailable: {source['detail']}")
    fresh = {item["key"]: item for item in generated}
    if len(fresh) != len(generated):
        raise Refused("manifest produced duplicate skill keys")
    row_list = [item for item in document["items"] if item.get("origin") == "grok_bot"]
    duplicates = sorted(key for key, n in Counter(row.get("key") for row in row_list).items() if n > 1)
    if duplicates:
        raise Refused(f"duplicate grok_bot keys in fixture: {duplicates}")
    rows = {row["key"]: row for row in row_list}
    if set(fresh) != set(rows):
        raise Refused(f"skill names differ: manifest-only={sorted(set(fresh) - set(rows))} fixture-only={sorted(set(rows) - set(fresh))}")
    blocks = [block for block in document["summary"] if block.get("id") == "grok_bot"]
    if len(blocks) != 1:
        raise Refused(f"expected one grok_bot summary block, found {len(blocks)}")
    if blocks[0]["count"] != len(row_list):
        raise Refused(f"summary count {blocks[0]['count']} != {len(row_list)} grok_bot rows")
    entries = [entry for entry in document["meta"]["sources"] if entry.get("id") == "grok_bot"]
    if len(entries) != 1:
        raise Refused(f"expected one grok_bot meta source, found {len(entries)}")
    for key, row in rows.items():
        row.update(fresh[key])
    entries[0].update({k: source[k] for k in ("label", "path", "state", "detail")})
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the fixture is out of date; never writes")
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--manifest", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        current = args.fixture.read_text(encoding="utf-8")
        updated = json.dumps(refresh(json.loads(current), args.manifest), ensure_ascii=False, indent=2) + "\n"
    except (Refused, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"refused: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if args.check:
        print("up to date" if updated == current else "out of date")
        return int(updated != current)
    if updated != current:
        args.fixture.write_text(updated, encoding="utf-8")
    print(f"wrote {args.fixture.name}" if updated != current else "unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
