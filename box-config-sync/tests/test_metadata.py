import os
from pathlib import Path
from unittest.mock import patch

from apply_support import ApplyFixture
from boxsync.domains.common import directory_names, walk_metadata
from boxsync.gitio import GitReader
from boxsync.hashing import tree_sha256
from boxsync.plan import _live
from boxsync.policy import Policy, is_ignored_metadata
from boxsync.reconcile import reconcile
from boxsync.snapshot import Context, collect


class MetadataTests(ApplyFixture):
    def add_metadata(self):
        root = self.live / "example"
        (root / "nested").mkdir()
        (root / "nested/notes.md").write_text("Useful notes.\n")
        for base in (self.live, root, root / "nested"):
            (base / "._SKILL.md").write_bytes(b"AppleDouble")
            (base / ".DS_Store").write_bytes(b"Finder")
            (base / "._directory").mkdir()
            (base / "._directory/hidden").write_bytes(b"metadata")
        return root

    def test_collection_hash_plan_apply_git_and_reconcile(self):
        root = self.add_metadata()
        files = _live(root)
        self.assertEqual(set(files), {"SKILL.md", "a.txt", "b.txt", "nested/notes.md"})
        rows, state = walk_metadata(root, Policy(), content=True, max_bytes=512 * 1024)
        self.assertEqual(state, "ok")
        self.assertEqual({r["path"] for r in rows}, set(files))
        self.assertEqual(directory_names(self.live, Policy()), (["example"], "ok"))
        before_hash = tree_sha256(root)
        (root / "._SKILL.md").write_bytes(b"Changed metadata")
        self.assertEqual(tree_sha256(root), before_hash)
        (self.tracked / "nested").mkdir()
        (self.tracked / "nested/notes.md").write_text("Useful notes.\n")
        self.commit()
        self.base = self.git("rev-parse", "HEAD").stdout.decode().strip()
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        self.reader = GitReader(self.repo, self.base)
        plan = self.plan("box-to-git")
        self.assertEqual({i["target_id"] for i in plan["items"]}, {"grok-workflow:example"})
        self.assertTrue(all(not any(is_ignored_metadata(p) for p in Path(f["path"]).parts)
                            for i in plan["items"] for f in i["files"]))
        self.approval(plan)
        with patch.dict(os.environ, self.env()):
            code, entry = self.apply(plan)
        self.assertEqual(code, 0, entry)
        work = self.state / "worktrees" / plan["plan_id"]
        reader = GitReader(work, entry["commit_sha"])
        self.assertEqual({f["path"] for f in reader.workflows()["items"][0]["files"]}, set(files))
        manifest = reader.file("grok-workflows/manifest.json")
        self.assertNotIn(b"._", manifest)
        self.assertNotIn(b".DS_Store", manifest)
        doc, _ = collect(Context(roots={"workflows": self.live}, selected=("workflows",),
                                 offline=True, now=self.now),
                         tool={"commit": self.base, "dirty": False, "version": "0.2.0"})
        self.assertEqual(reconcile(doc, reader.workflows(), now=self.now)["summary"], {"aligned": 1})
        self.assertEqual((root / "._SKILL.md").read_bytes(), b"Changed metadata")

    def test_tracked_metadata_and_hidden_file_policy(self):
        for relative in ("._top/SKILL.md", "._topfile", ".DS_Store", "example/._SKILL.md",
                         "example/._folder/notes.md", "example/.DS_Store"):
            path = self.repo / "grok-workflows/skills-user" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Metadata")
        self.commit()
        rows = GitReader(self.repo, "HEAD").workflows()
        self.assertEqual(rows["state"], "ok")
        self.assertEqual(len(rows["items"]), 1)
        self.assertEqual({f["path"] for f in rows["items"][0]["files"]}, {"SKILL.md", "a.txt", "b.txt"})
        policy = Policy()
        for name in (".env", ".git", ".library-fingerprint", "notes.md"):
            self.assertFalse(is_ignored_metadata(name))
        self.assertTrue(policy.denied_path(".env"))
        self.assertFalse(policy.denied_path(".git"))
        self.assertFalse(policy.denied_path(".library-fingerprint"))

    def test_git_to_box_preserves_metadata(self):
        root = self.add_metadata()
        (root / "nested/notes.md").unlink()
        plan = self.plan("git-to-box")
        self.approval(plan)
        with patch.dict(os.environ, self.env()):
            code, entry = self.apply(plan)
        self.assertEqual(code, 0, entry)
        self.assertEqual((root / "._SKILL.md").read_bytes(), b"AppleDouble")
        self.assertEqual(_live(root), _live(self.tracked))
