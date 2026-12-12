"""Seven mandated refusal cases through CLI, real subprocess test double."""
import copy
from datetime import timedelta
import os
from unittest.mock import patch

from apply_support import ApplyFixture, OWNER, BOT, COMMENT, OTHER
from boxsync.plan import canonical, _live, plan_sha256


class ApprovalTests(ApplyFixture):
    def test_seven_refusals_leave_target_and_backups_untouched(self):
        plan = self.plan()
        for case in ('bot', 'revision2', 'outside_window', 'wrong_line', 'reused', 'self_approval', 'no_revision'):
            data = self.approval(plan)
            comment = data['comments'][0]
            marker = self.state / 'consumed' / ('approval-' + COMMENT)
            if case == 'bot':
                comment['author_id'] = BOT
            elif case == 'revision2':
                comment['revision'] = 2
            elif case == 'outside_window':
                comment['created_at'] = (self.now - timedelta(seconds=1)).isoformat()
            elif case == 'wrong_line':
                comment['content'] = comment['content'].replace('box=fixture', 'box=another')
            elif case == 'reused':
                marker.parent.mkdir(mode=0o700)
                marker.write_text('previously consumed')
            elif case == 'self_approval':
                data['identity']['user_id'] = OWNER
            elif case == 'no_revision':
                del comment['revision']
            self.data.write_bytes(canonical(data))
            with self.subTest(case=case):
                code, result = self.cli_apply(plan)
                self.assertEqual(code, 4, result)
                self.assertEqual(_live(self.live / 'example'), self.before)
                self.assertFalse((self.state / 'backups').exists())
            if marker.exists():
                marker.unlink()
        self.approval(plan)
        self.assertEqual(self.cli_apply(plan)[0], 0)

    def test_policy_is_pinned_not_worktree_copy(self):
        plan = self.plan()
        self.approval(plan, author_id=BOT)
        # Changing a policy worktree also violates the tool-tree guard.
        policy = self.repo / 'box-config-sync/approvers.json'
        policy.write_bytes(canonical({'members': [BOT], 'denied_members': []}))
        code, entry = self.apply(plan)
        self.assertEqual(code, 4)
        self.assertEqual(_live(self.live / 'example'), self.before)

    def test_duplicate_line_missing_identity_wrong_issue_and_revision_boolean(self):
        plan = self.plan()
        for kind in ('duplicate', 'identity', 'issue', 'boolean'):
            data = self.approval(plan)
            if kind == 'duplicate':
                data['comments'][0]['content'] *= 2
            elif kind == 'identity':
                data['identity'] = {'email': 'untrusted@example.invalid'}
            elif kind == 'issue':
                data['comments'][0]['issue_id'] = OTHER
            else:
                data['comments'][0]['revision'] = True
            self.data.write_bytes(canonical(data))
            with self.subTest(kind=kind):
                self.assertEqual(self.apply(plan)[0], 4)
        self.assertFalse((self.state / 'backups').exists())

    def test_plan_integrity_ttl_deletes_and_reuse(self):
        plan = self.plan()
        self.approval(plan)
        changed = copy.deepcopy(plan)
        changed['items'][0]['files'][0]['after_bytes'] += 1
        self.assertEqual(self.apply(changed)[0], 4)
        changed = copy.deepcopy(plan)
        changed['expires_at'] = (self.now - timedelta(seconds=1)).isoformat()
        changed['plan_sha256'] = plan_sha256(changed)
        self.assertEqual(self.apply(changed)[0], 4)
        self.assertEqual(self.apply(plan)[0], 0)
        self.assertEqual(self.apply(plan)[0], 4)

    def test_l2_switch_fails_closed(self):
        policy = self.repo / 'box-config-sync/approvers.json'
        import json
        data = json.loads(policy.read_bytes())
        data['require_signature'] = True
        policy.write_bytes(canonical(data))
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.decode().strip()
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        from boxsync.gitio import GitReader
        self.reader = GitReader(self.repo, self.base)
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual((code, entry['reason']), (4, 'signature_required'))

    def test_approval_cli_grammar_never_permits_writes(self):
        from boxsync.multica_cli import ApprovalCliRunner, CommandNotAllowed
        runner = ApprovalCliRunner(interval=0)
        with patch('subprocess.Popen', side_effect=AssertionError('spawned')):
            for args in [('issue', 'update', 'ACM-931'), ('agent', 'list'),
                         ('issue', 'comment', 'add', 'ACM-931'), ('auth', 'login')]:
                with self.subTest(args=args), self.assertRaises(CommandNotAllowed):
                    runner.run(args)
