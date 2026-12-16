"""Local-only Git worktree delivery, commit readback and verified bundle."""
import json
import os
import subprocess
import sys
from unittest.mock import patch

from apply_support import ApplyFixture, OTHER
from boxsync.gitio import GitReader
from boxsync.plan import _live, _tree
from boxsync.rollback import rollback
from boxsync.reconcile import reconcile
from boxsync.snapshot import Context, collect
from support import REPO


class GitApplyTests(ApplyFixture):
    def test_box_to_git_local_commit_bundle_and_rollback(self):
        plan = self.plan('box-to-git')
        self.approval(plan)
        calls = []
        real_run = subprocess.run
        def spy(argv, **kwargs):
            calls.append(argv)
            self.assertNotEqual(argv[0], 'gh')
            self.assertNotIn('push', argv)
            return real_run(argv, **kwargs)
        env = self.env()
        with patch.dict(os.environ, env), patch('subprocess.run', side_effect=spy):
            code, entry = self.apply(plan)
        self.assertEqual(code, 0, entry)
        work = self.state / 'worktrees' / plan['plan_id']
        self.assertTrue(work.is_dir())
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout.decode().strip(), self.base)
        self.assertEqual(self.git('status', '--porcelain').stdout, b'')
        self.assertEqual(_live(self.live / 'example'), self.before)
        self.assertEqual(_live(work / 'grok-workflows/skills-user/example'), self.before)
        self.assertEqual(self.git('status', '--porcelain', repo=work).stdout, b'')
        self.git('bundle', 'verify', str(self.state / entry['bundle_path']))
        sys.path.insert(0, str(REPO / 'multica-board/backend'))
        from multica_board.skill_grok_export import _manifest, _verify
        manifest = _manifest(work / 'grok-workflows')
        self.assertTrue(all(_verify(work / 'grok-workflows', f)[0]['state'] == 'ok' for f in manifest['files']))
        doc, _ = collect(Context(roots={'workflows': self.live}, selected=('workflows',),
                                 offline=True, now=self.now),
                         tool={'commit': self.base, 'dirty': False, 'version': '0.2.0'})
        self.assertEqual(reconcile(doc, GitReader(work, entry['commit_sha']).workflows(), now=self.now)['summary'], {'aligned': 1})
        self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'])
        with patch.dict(os.environ, env), patch('subprocess.run', side_effect=spy):
            code, restored = rollback(entry['audit_id'], self.reader, self.live, self.state,
                issue='ACM-931', approval_sig=self.signature, approval_payload=self.payload, action='rollback', base=self.base,
                box='fixture', now=self.now + __import__('datetime').timedelta(seconds=3))
        self.assertEqual(code, 0, restored)
        git = GitReader(self.repo, restored['commit_sha'])
        self.assertEqual(git.workflows()['items'][0]['tree_sha256'], _tree(_live(self.tracked)))
        self.git('bundle', 'verify', str(self.state / restored['bundle_path']))
        self.assertTrue(any('commit' in c for c in calls))
        self.assertTrue(any('bundle' in c for c in calls))

    def test_dirty_repo_and_untrusted_head_refused(self):
        plan = self.plan('box-to-git')
        self.approval(plan)
        (self.repo / 'untracked').write_text('Keep this')
        self.assertEqual(self.apply(plan)[0], 4)
        self.assertFalse((self.state / 'worktrees').exists())
        self.assertFalse((self.state / 'backups').exists())
