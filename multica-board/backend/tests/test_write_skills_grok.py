import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "multica-board/web/fixtures/write-skills-grok.py"
FIXTURE = ROOT / "multica-board/web/fixtures/skills-grok/skills.json"
MANIFEST = ROOT / "instructions-governance/grok-bots-manifest.json"


def dump(document):
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


class WriteSkillsGrokTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.fixture = self.dir / "skills.json"
        self.manifest = self.dir / "manifest.json"
        self.fixture.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
        self.manifest.write_text(MANIFEST.read_text(encoding="utf-8"), encoding="utf-8")

    def run_script(self, *flags):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--fixture", str(self.fixture), "--manifest", str(self.manifest), *flags],
            capture_output=True, text=True,
        )

    def load(self):
        return json.loads(self.fixture.read_text(encoding="utf-8"))

    def store(self, document):
        self.fixture.write_text(dump(document), encoding="utf-8")

    def assert_refused_untouched(self, **options):
        """Both modes exit 2, print a reason, and leave the fixture bytes alone."""
        before = self.fixture.read_bytes()
        mtime = self.fixture.stat().st_mtime_ns
        for flags in ((), ("--check",)):
            result = self.run_script(*flags)
            self.assertEqual(result.returncode, 2, (flags, result.stdout, result.stderr))
            self.assertIn("refused", result.stderr)
            self.assertEqual(self.fixture.read_bytes(), before, flags)
            self.assertEqual(self.fixture.stat().st_mtime_ns, mtime, flags)

    def test_committed_fixture_is_current(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "up to date"), result.stderr)

    def test_regeneration_is_byte_stable_and_check_does_not_write(self):
        before = self.fixture.read_bytes()
        mtime = self.fixture.stat().st_mtime_ns
        for _ in range(2):
            self.assertEqual(self.run_script().returncode, 0)
            self.assertEqual(self.fixture.read_bytes(), before)
        self.assertEqual(self.fixture.stat().st_mtime_ns, mtime)
        result = self.run_script("--check")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "up to date"))
        self.assertEqual(self.fixture.stat().st_mtime_ns, mtime)

    def test_stale_row_is_reported_then_fixed_without_touching_other_data(self):
        document = self.load()
        original = copy.deepcopy(document)
        rows = [item for item in document["items"] if item["origin"] == "grok_bot"]
        rows[0]["channel_detail"] = "STALE"
        rows[0]["grok_bots"][0]["name"] = "旧名"
        rows[1]["related_skill_name"] = "kept"
        rows[1]["runtime_evidence"] = {"kept": True}
        document["meta"]["sources"][0]["detail"] = "old"
        document["generated_at"] = "kept"
        self.store(document)
        stale = self.fixture.read_bytes()
        result = self.run_script("--check")
        self.assertEqual((result.returncode, result.stdout.strip()), (1, "out of date"))
        self.assertEqual(self.fixture.read_bytes(), stale)
        self.assertEqual(self.run_script().returncode, 0)
        fixed = self.load()
        self.assertEqual(fixed["items"][next(i for i, r in enumerate(fixed["items"]) if r["origin"] == "grok_bot")], original["items"][next(i for i, r in enumerate(original["items"]) if r["origin"] == "grok_bot")])
        self.assertEqual([r for r in fixed["items"] if r["origin"] != "grok_bot"], [r for r in original["items"] if r["origin"] != "grok_bot"])
        by_key = {r["key"]: r for r in fixed["items"] if r["origin"] == "grok_bot"}
        kept = [r for r in rows if r["key"] != rows[0]["key"]][0]
        self.assertEqual(by_key[kept["key"]]["related_skill_name"], "kept")
        self.assertEqual(by_key[kept["key"]]["runtime_evidence"], {"kept": True})
        self.assertEqual(fixed["meta"]["sources"], original["meta"]["sources"])
        self.assertEqual(fixed["generated_at"], "kept")
        self.assertEqual(self.run_script("--check").returncode, 0)

    def duplicate_at(self, where):
        document = self.load()
        items = document["items"]
        grok = [i for i, item in enumerate(items) if item["origin"] == "grok_bot"]
        clone = copy.deepcopy(items[grok[2]])
        clone["channel_detail"] = "STALE DUPLICATE"
        count = len(grok)
        index = {"start": 0, "adjacent": grok[2] + 1, "end": len(items)}[where]
        items.insert(index, clone)
        next(b for b in document["summary"] if b["id"] == "grok_bot")["count"] = count
        self.store(document)

    def test_duplicate_key_is_refused_wherever_it_sits(self):
        for where in ("start", "adjacent", "end"):
            with self.subTest(where=where):
                self.setUp()
                self.duplicate_at(where)
                self.assert_refused_untouched()
                self.assertIn("duplicate grok_bot keys", self.run_script().stderr)

    def test_duplicate_key_is_refused_even_when_summary_matches_actual_rows(self):
        self.duplicate_at("start")
        document = self.load()
        next(b for b in document["summary"] if b["id"] == "grok_bot")["count"] = 9
        self.store(document)
        self.assert_refused_untouched()
        self.assertIn("duplicate grok_bot keys", self.run_script().stderr)

    def test_summary_count_must_match_actual_rows(self):
        for wrong in (7, 9, 0):
            with self.subTest(wrong=wrong):
                self.setUp()
                document = self.load()
                next(b for b in document["summary"] if b["id"] == "grok_bot")["count"] = wrong
                self.store(document)
                self.assert_refused_untouched()
                self.assertIn("summary count", self.run_script().stderr)

    def test_name_set_mismatch_is_refused(self):
        document = self.load()
        index = next(i for i, item in enumerate(document["items"]) if item["origin"] == "grok_bot")
        del document["items"][index]
        next(b for b in document["summary"] if b["id"] == "grok_bot")["count"] -= 1
        self.store(document)
        self.assert_refused_untouched()
        self.assertIn("manifest-only", self.run_script().stderr)
        self.setUp()
        document = self.load()
        extra = copy.deepcopy(next(item for item in document["items"] if item["origin"] == "grok_bot"))
        extra["key"], extra["name"] = "grok_bot:not-in-manifest", "not-in-manifest"
        document["items"].append(extra)
        next(b for b in document["summary"] if b["id"] == "grok_bot")["count"] += 1
        self.store(document)
        self.assert_refused_untouched()
        self.assertIn("fixture-only", self.run_script().stderr)

    def test_source_anomalies_are_refused(self):
        self.manifest.write_text("{not json", encoding="utf-8")
        self.assert_refused_untouched()
        self.manifest.write_text(json.dumps({"schema": "wrong", "bots": []}), encoding="utf-8")
        self.assert_refused_untouched()
        self.manifest.unlink()
        self.assert_refused_untouched()

    def test_bot_without_skills_updates_only_source_detail(self):
        original = self.load()
        manifest = json.loads(self.manifest.read_text(encoding="utf-8"))
        manifest["bots"].append({"id": "fixture-empty-bot", "name": "Empty Bot", "skills": []})
        self.manifest.write_text(dump(manifest), encoding="utf-8")
        before = self.fixture.read_bytes()
        mtime = self.fixture.stat().st_mtime_ns
        result = self.run_script("--check")
        self.assertEqual((result.returncode, result.stdout.strip()), (1, "out of date"))
        self.assertEqual(self.fixture.read_bytes(), before)
        self.assertEqual(self.fixture.stat().st_mtime_ns, mtime)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        fixed = self.load()
        source = next(s for s in fixed["meta"]["sources"] if s["id"] == "grok_bot")
        self.assertIn(f"{len(manifest['bots'])} 个 Bot", source["detail"])
        expected = copy.deepcopy(original)
        next(s for s in expected["meta"]["sources"] if s["id"] == "grok_bot")["detail"] = source["detail"]
        self.assertEqual(fixed, expected)
        refreshed = self.fixture.read_bytes()
        mtime = self.fixture.stat().st_mtime_ns
        for flags in ((), (), ("--check",)):
            result = self.run_script(*flags)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.fixture.read_bytes(), refreshed)
            self.assertEqual(self.fixture.stat().st_mtime_ns, mtime)

    def test_duplicate_summary_or_meta_source_is_refused(self):
        for field in ("summary", "sources"):
            with self.subTest(field=field):
                self.setUp()
                document = self.load()
                entries = document["summary"] if field == "summary" else document["meta"]["sources"]
                entries.append(copy.deepcopy(next(e for e in entries if e["id"] == "grok_bot")))
                self.store(document)
                self.assert_refused_untouched()

    def test_malformed_or_missing_fixture_structure_is_refused(self):
        document = self.load()
        document["summary"] = [b for b in document["summary"] if b["id"] != "grok_bot"]
        self.store(document)
        self.assert_refused_untouched()
        self.setUp()
        document = self.load()
        document["meta"]["sources"] = []
        self.store(document)
        self.assert_refused_untouched()
        self.setUp()
        self.fixture.write_text("{broken", encoding="utf-8")
        self.assert_refused_untouched()
        self.fixture.unlink()
        for flags in ((), ("--check",)):
            self.assertEqual(self.run_script(*flags).returncode, 2)
            self.assertFalse(self.fixture.exists())


if __name__ == "__main__":
    unittest.main()
