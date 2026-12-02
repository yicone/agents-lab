"""Refresh the Grok Bot part of `skills-grok/skills.json` from the Git manifest.

Run: python3 multica-board/web/fixtures/write-skills-grok.py [--check]

Source: instructions-governance/grok-bots-manifest.json, read through the same
`grok_bot_skills()` that serves GET /api/skills. Only manifest-derived fields of
the existing `origin == "grok_bot"` items and the `grok_bot` entry of
`meta.sources` are rewritten (bot names, evidence, channel/evidence detail, source
detail). Workspace/inventory rows, other keys (e.g. runtime_evidence) and the
snapshot timestamps are kept. The manifest mtime is not copied, so reruns are
byte-stable. If the manifest's skill names differ from the fixture's, the script
stops: rows cannot be added or removed without a live /api/skills snapshot.
--check exits 1 when the fixture is out of date, without writing.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "multica-board/backend"))
from multica_board.skill_grok_bots import grok_bot_skills  # noqa: E402

FIXTURE = Path(__file__).parent / "skills-grok/skills.json"


def refresh(document: dict) -> dict:
    generated, source = grok_bot_skills()
    if source["state"] != "ok":
        raise SystemExit(f"manifest unavailable: {source['detail']}")
    fresh = {item["key"]: item for item in generated}
    rows = {item["key"]: item for item in document["items"] if item.get("origin") == "grok_bot"}
    if set(fresh) != set(rows):
        raise SystemExit(f"skill names differ: manifest-only={sorted(set(fresh) - set(rows))} fixture-only={sorted(set(rows) - set(fresh))}")
    for key, row in rows.items():
        row.update(fresh[key])
    for entry in document["meta"]["sources"]:
        if entry.get("id") == "grok_bot":
            entry.update({k: source[k] for k in ("label", "path", "state", "detail")})
    count = next(block for block in document["summary"] if block["id"] == "grok_bot")["count"]
    if count != len(fresh):
        raise SystemExit(f"summary count {count} != {len(fresh)} grok_bot rows")
    return document


def main() -> int:
    current = FIXTURE.read_text(encoding="utf-8")
    updated = json.dumps(refresh(json.loads(current)), ensure_ascii=False, indent=2) + "\n"
    if "--check" in sys.argv:
        print("up to date" if updated == current else "out of date")
        return int(updated != current)
    FIXTURE.write_text(updated, encoding="utf-8")
    print(f"wrote {FIXTURE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
