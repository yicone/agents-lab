"""Optimistic locks, old-inode races, conditional recovery, durable locks."""
import fcntl
import json
import os
from unittest.mock import patch

from apply_support import ApplyFixture, COMMENT, OTHER
from boxsync.plan import _live, _tree, canonical
from boxsync.rollback import rollback
from boxsync.transaction import locked
from boxsync.approval import Refused


class FileApplyTests(ApplyFixture):
    def test_optimistic_conflict_does_not_write_target_or_backup(self):
        plan = self.plan()
        self.approval(plan)
        (self.live / 'example/a.txt').write_bytes(b'External before apply.\n')
        before = _live(self.live / 'example')
        code, entry = self.apply(plan)
        self.assertEqual((code, entry['result']), (5, 'conflict'))
        self.assertEqual(_live(self.live / 'example'), before)
        self.assertFalse((self.state / 'backups').exists())
        self.assertEqual(json.loads((self.state / 'audit.jsonl').read_text())['result'], 'conflict')

    def test_old_inode_write_is_saved_in_lost_and_target_locked(self):
        plan = self.plan()
        self.approval(plan)
        external = b'External content written into old inode.\n'
        handle = os.open(self.live / 'example/a.txt', os.O_WRONLY)
        self.addCleanup(os.close, handle)
        def race(stage, root, path):
            if stage == 'before_install' and path == 'example/a.txt':
                os.ftruncate(handle, 0)
                os.write(handle, external)
        code, entry = self.apply(plan, hook=race)
        self.assertEqual((code, entry['result']), (8, 'concurrent_conflict'))
        self.assertTrue(any(p.read_bytes() == external for p in (self.state / 'lost').rglob('*') if p.is_file()))
        self.assertTrue((self.state / 'locked/grok-workflow:example').exists())
        self.assertEqual(_live(self.live / 'example'), self.before)
        self.approval(plan, comment_id=OTHER)
        self.assertEqual(self.apply(plan, comment_id=OTHER)[0], 4)

    def test_new_link_conflict_through_full_cli_apply_preserves_external_file(self):
        # Real plan and skill_guard approve the existing-file update. Publishing
        # its replacement creates a new target link; no gate is mocked/relaxed.
        plan = self.plan()
        self.assertEqual(plan['gate']['state'], 'fallback')
        self.approval(plan, created_at=self.now.isoformat())
        real_link = os.link
        injected = False
        external = b'External newly created target during publication.\n'
        def race(source, target, **kwargs):
            nonlocal injected
            if str(source).startswith('new-') and target == 'b.txt' and not injected:
                self.assertFalse((self.live / 'example/b.txt').exists())
                (self.live / 'example/b.txt').write_bytes(external)
                injected = True
            return real_link(source, target, **kwargs)
        with patch('boxsync.transaction.os.link', side_effect=race):
            code, entry = self.cli_apply(plan)
        self.assertTrue(injected)
        self.assertEqual((code, entry['result']), (8, 'concurrent_conflict'))
        self.assertIsNotNone(entry['approval'])
        self.assertTrue((self.state / entry['backup_path'] / 'backup-manifest.json').is_file())
        self.assertTrue((self.state / 'consumed' / plan['plan_sha256']).is_file())
        self.assertTrue((self.state / 'locked/grok-workflow:example').is_file())
        self.assertEqual((self.live / 'example/b.txt').read_bytes(), external)
        self.assertEqual((self.live / 'example/a.txt').read_bytes(), self.before['a.txt'])
        self.assertTrue(any(p.read_bytes() == external for p in (self.state / 'lost').rglob('*') if p.is_file()))
        self.assertEqual(json.loads((self.state / 'last-gate.json').read_bytes())['result'], 'pass')

    def test_new_plan_file_remains_blocked_by_unchanged_skill_guard(self):
        (self.tracked / 'new.txt').write_bytes(b'Git created note.\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.decode().strip()
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        from boxsync.gitio import GitReader
        self.reader = GitReader(self.repo, self.base)
        plan = self.plan(allow_create=True)
        self.approval(plan)
        self.assertEqual(plan['gate']['state'], 'block')
        code, entry = self.cli_apply(plan)
        self.assertEqual((code, entry['reason']), (4, 'gate_blocked'))
        self.assertFalse((self.state / 'backups').exists())
        self.assertEqual(_live(self.live / 'example'), self.before)

    def test_recovery_only_restores_files_still_matching_tool_output(self):
        plan = self.plan()
        self.approval(plan)
        def race(stage, root, path):
            if stage == 'before_install' and path == 'example/b.txt':
                (root / 'example/a.txt').write_bytes(b'External newer first note.\n')
                (root / path).write_bytes(b'External newer second note.\n')
        code, entry = self.apply(plan, hook=race)
        self.assertEqual(code, 8)
        self.assertEqual((self.live / 'example/a.txt').read_bytes(), b'External newer first note.\n')
        self.assertIn('example/a.txt', entry['targets'][0]['conflict_files'])

    def test_second_file_io_failure_restores_tree_exit6(self):
        plan = self.plan()
        self.approval(plan)
        def fail(stage, root, path):
            if stage == 'before_install' and path == 'example/b.txt':
                raise OSError('injected disk error')
        code, entry = self.apply(plan, hook=fail)
        self.assertEqual((code, entry['result']), (6, 'rolled_back'))
        self.assertEqual(_tree(_live(self.live / 'example')), _tree(self.before))
        self.assertFalse((self.state / 'locked/grok-workflow:example').exists())

    def test_recovery_io_failure_exit7_and_later_apply_refused(self):
        plan = self.plan()
        self.approval(plan)
        installed = False
        def fail(stage, root, path):
            nonlocal installed
            if stage == 'after_install' and path == 'example/a.txt':
                installed = True
            if stage == 'before_install' and (path == 'example/b.txt' or installed):
                raise OSError('injected rollback error')
        code, entry = self.apply(plan, hook=fail)
        self.assertEqual((code, entry['result']), (7, 'rollback_failed'))
        self.assertTrue((self.state / 'locked/grok-workflow:example').exists())
        # A fresh plan and comment cannot bypass the target lock.
        self.now += __import__('datetime').timedelta(seconds=10)
        fresh = self.plan()
        self.approval(fresh, comment_id=OTHER)
        self.assertEqual(self.apply(fresh, comment_id=OTHER)[0], 4)

    def test_success_reconcile_rollback_audit_and_permissions(self):
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual(code, 0, entry)
        self.assertEqual(_live(self.live / 'example'), _live(self.tracked))
        from boxsync.snapshot import Context, collect
        from boxsync.reconcile import reconcile
        doc, _ = collect(Context(roots={'workflows': self.live}, selected=('workflows',),
                                 offline=True, now=self.now),
                         tool={'commit': self.base, 'dirty': False, 'version': '0.2.0'})
        report = reconcile(doc, self.reader.workflows(), now=self.now)
        self.assertEqual(report['summary'], {'aligned': 1})
        self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'])
        code, restored = rollback(entry['audit_id'], self.reader, self.live, self.state,
            issue='ACM-931', approval_sig=self.signature, approval_payload=self.payload, action='rollback', base=self.base,
            box='fixture', now=self.now + __import__('datetime').timedelta(seconds=3))
        self.assertEqual(code, 0, restored)
        self.assertEqual(_live(self.live / 'example'), self.before)
        from boxsync.audit import SCHEMA
        from boxsync.validation import validate
        try:
            import jsonschema
        except ImportError:
            jsonschema = None  # Production and core tests remain stdlib-only.
        for line in (self.state / 'audit.jsonl').read_bytes().splitlines():
            record = json.loads(line)
            validate(record, SCHEMA['$defs']['audit'], SCHEMA)
            if jsonschema is not None:
                jsonschema.Draft202012Validator({'$ref': '#/$defs/audit', '$defs': SCHEMA['$defs']}).validate(record)
            for text in [*self.before.values(), *(_live(self.tracked).values())]:
                self.assertNotIn(text.strip(), line)
        import stat
        for path in (self.state / entry['backup_path']).iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        import sys
        from support import REPO
        sys.path.insert(0, str(REPO / 'skills-governance/scripts'))
        import gate_record
        self.assertEqual(gate_record.read(self.state / 'last-gate.json')['source'], 'skill_guard')

    def test_rollback_whole_tree_check_and_reused_approval(self):
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual(code, 0)
        self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'])
        (self.live / 'example/b.txt').write_bytes(b'Later external edit.\n')
        before = _live(self.live / 'example')
        code, result = rollback(entry['audit_id'], self.reader, self.live, self.state,
            issue='ACM-931', approval_sig=self.signature, approval_payload=self.payload, action='rollback', base=self.base,
            box='fixture', now=self.now + __import__('datetime').timedelta(seconds=3))
        self.assertEqual(code, 5)
        self.assertEqual(_live(self.live / 'example'), before)

    def test_flock_blocks_second_writer(self):
        plan = self.plan()
        self.approval(plan)
        with locked(self.state):
            with self.assertRaises(Refused):
                self.apply(plan)
        self.assertFalse((self.state / 'backups').exists())

    def test_symlink_parent_and_backup_tampering_fail_closed(self):
        plan = self.plan()
        self.approval(plan)
        outside = self.root / 'outside'
        outside.mkdir()
        (self.state / 'backups').symlink_to(outside)
        self.assertEqual(self.apply(plan)[0], 4)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(_live(self.live / 'example'), self.before)

    def test_rollback_detects_tampered_backup_without_writing_target(self):
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual(code, 0)
        manifest = json.loads((self.state / entry['backup_path'] / 'backup-manifest.json').read_bytes())
        blob = next(r['blob'] for r in manifest['files'] if r['blob'])
        (self.state / entry['backup_path'] / blob).write_bytes(b'Tampered backup.\n')
        before = _live(self.live / 'example')
        self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'])
        code, entry = rollback(entry['audit_id'], self.reader, self.live, self.state,
            issue='ACM-931', approval_sig=self.signature, approval_payload=self.payload, action='rollback', base=self.base,
            box='fixture', now=self.now + __import__('datetime').timedelta(seconds=3))
        self.assertEqual(code, 4)
        self.assertEqual(_live(self.live / 'example'), before)

    def test_delete_file_requires_flag_and_rollback_restores_it(self):
        (self.tracked / 'b.txt').unlink()
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.decode().strip()
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        from boxsync.gitio import GitReader
        self.reader = GitReader(self.repo, self.base)
        plan = self.plan(allow_delete=True)
        self.approval(plan)
        self.assertEqual(self.apply(plan)[0], 4)
        self.assertFalse((self.state / 'backups').exists())
        code, entry = self.apply(plan, allow_delete=True)
        self.assertEqual(code, 0, entry)
        self.assertFalse((self.live / 'example/b.txt').exists())
        self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'])
        code, restored = rollback(entry['audit_id'], self.reader, self.live, self.state,
            issue='ACM-931', approval_sig=self.signature, approval_payload=self.payload, action='rollback', base=self.base,
            box='fixture', now=self.now + __import__('datetime').timedelta(seconds=3))
        self.assertEqual(code, 0, restored)
        self.assertEqual(_live(self.live / 'example'), self.before)

    def test_readback_conflict_preserves_external_bytes(self):
        plan = self.plan()
        self.approval(plan)
        external = b'External content after replacement.\n'
        def race(stage, root, path):
            if stage == 'after_install' and path == 'example/a.txt':
                (root / path).write_bytes(external)
        code, entry = self.apply(plan, hook=race)
        self.assertEqual(code, 8)
        self.assertEqual((self.live / 'example/a.txt').read_bytes(), external)
        self.assertTrue(any(p.read_bytes() == external for p in (self.state / 'lost').rglob('*') if p.is_file()))

    def test_staged_body_tampering_cannot_reach_target(self):
        plan = self.plan()
        self.approval(plan)
        staged = self.state / 'plans' / plan['plan_id'] / 'staging/root/example/a.txt'
        staged.write_bytes(b'Tampered staged data.\n')
        self.assertEqual(self.apply(plan)[0], 4)
        self.assertEqual(_live(self.live / 'example'), self.before)
        self.assertFalse((self.state / 'backups').exists())

    def test_fingerprint_is_read_only_and_unknown_hash_scope_is_not_guessed(self):
        fingerprint = self.live / '.library-fingerprint'
        fingerprint.write_bytes(canonical({'example': 'a' * 64}))
        before = fingerprint.read_bytes()
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual(code, 0, entry)
        self.assertEqual(fingerprint.read_bytes(), before)
        self.assertEqual(entry['targets'][0]['fingerprint_state'], 'format_unconfirmed')

    def test_io_failure_does_not_hide_an_external_edit_to_unwritten_file(self):
        plan = self.plan()
        self.approval(plan)
        def fail(stage, root, path):
            if stage == 'before_install' and path == 'example/b.txt':
                (root / 'example/b.txt').write_bytes(b'External edit before I/O failure.\n')
                raise OSError('own I/O failure together with external edit')
        code, entry = self.apply(plan, hook=fail)
        self.assertEqual(code, 8, entry)
        self.assertEqual((self.live / 'example/b.txt').read_bytes(), b'External edit before I/O failure.\n')
