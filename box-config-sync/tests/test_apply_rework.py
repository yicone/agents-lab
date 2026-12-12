"""ACM-1058 rework: fresh audit-bound recovery and private-only staging."""
from datetime import timedelta
import json
import os
import stat
from types import SimpleNamespace
from unittest.mock import patch

from apply_support import ApplyFixture, COMMENT, OTHER
from boxsync.approval import Refused
from boxsync.plan import _live, canonical
from boxsync.rollback import rollback
from boxsync.transaction import check_filesystem


class ReworkTests(ApplyFixture):
    def rollback(self, entry, *, now, comment=OTHER):
        return rollback(entry['audit_id'], self.reader, self.live, self.state, self.cli,
                        issue='ACM-931', comment_id=comment, action='rollback', base=self.base,
                        box='fixture', now=now)

    def test_fresh_approval_after_25_hours_restores_expired_plan(self):
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual(code, 0, entry)
        late = self.now + timedelta(hours=25)
        self.now = late
        data = self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'])
        # First reject a fresh comment bound to the wrong audit.
        wrong = json.loads(canonical(data))
        wrong['comments'][0]['content'] = wrong['comments'][0]['content'].replace(entry['audit_id'], COMMENT)
        self.data.write_bytes(canonical(wrong))
        self.assertEqual(self.rollback(entry, now=late + timedelta(seconds=3))[0], 4)
        # The new approval still has its own mandatory expiry, independent of age.
        expired = json.loads(canonical(data))
        expired['comments'][0]['content'] = expired['comments'][0]['content'].split('expires=')[0] + 'expires=' + late.isoformat()
        self.data.write_bytes(canonical(expired))
        self.assertEqual(self.rollback(entry, now=late + timedelta(seconds=3))[0], 4)
        self.data.write_bytes(canonical(data))
        code, restored = self.rollback(entry, now=late + timedelta(seconds=3))
        self.assertEqual(code, 0, restored)
        self.assertEqual(restored['rollback_of'], entry['audit_id'])
        self.assertEqual(restored['approval']['comment_id'], OTHER)
        self.assertEqual(_live(self.live / 'example'), self.before)
        self.assertEqual(self.rollback(entry, now=late + timedelta(seconds=4))[0], 4)

    def test_30_day_old_audit_accepts_new_owner_approval(self):
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual(code, 0)
        self.now += timedelta(days=30)
        self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'])
        code, restored = self.rollback(entry, now=self.now + timedelta(seconds=3))
        self.assertEqual(code, 0, restored)
        self.assertEqual(_live(self.live / 'example'), self.before)

    def test_apply_and_rollback_never_create_temporary_skill_entries(self):
        plan = self.plan()
        self.approval(plan)
        directory = (self.live / 'example').stat()
        real_open, real_rename, real_link = os.open, os.rename, os.link
        observed = []
        def in_skill(fd):
            info = os.fstat(fd) if fd is not None else None
            return info is not None and (info.st_dev, info.st_ino) == (directory.st_dev, directory.st_ino)
        def opened(path, flags, *args, **kwargs):
            if flags & os.O_CREAT and in_skill(kwargs.get('dir_fd')):
                self.assertIn(path, self.before)
            return real_open(path, flags, *args, **kwargs)
        def renamed(source, target, **kwargs):
            if in_skill(kwargs.get('src_dir_fd')):
                self.assertFalse(in_skill(kwargs.get('dst_dir_fd')))
                self.assertTrue(str(target).startswith('old-'))
                observed.append('retire')
            return real_rename(source, target, **kwargs)
        def linked(source, target, **kwargs):
            if in_skill(kwargs.get('dst_dir_fd')):
                self.assertIn(target, self.before)
                self.assertFalse(in_skill(kwargs.get('src_dir_fd')))
                observed.append('publish')
            return real_link(source, target, **kwargs)
        def inspect(stage, root, path):
            self.assertTrue({p.name for p in (self.live / 'example').iterdir()} <= set(self.before))
        with patch('os.open', side_effect=opened), patch('os.rename', side_effect=renamed), patch('os.link', side_effect=linked):
            code, entry = self.apply(plan, hook=inspect)
            self.assertEqual(code, 0, entry)
            self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'])
            code, restored = self.rollback(entry, now=self.now + timedelta(seconds=3))
            self.assertEqual(code, 0, restored)
        self.assertEqual(observed.count('retire'), 4)
        self.assertEqual(observed.count('publish'), 4)
        self.assertEqual(_live(self.live / 'example'), self.before)
        self.assertFalse(any(p.is_file() for p in (self.state / 'transactions').rglob('*')))
        for path in (self.state / 'transactions').rglob('*'):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)

    def test_cross_device_staging_is_refused_before_target_or_backup_write(self):
        plan = self.plan()
        self.approval(plan)
        identity = self.state.stat()
        real_fstat = os.fstat
        def other_device(fd):
            info = real_fstat(fd)
            if (info.st_dev, info.st_ino) == (identity.st_dev, identity.st_ino):
                return SimpleNamespace(st_dev=info.st_dev + 1)
            return info
        with patch('boxsync.transaction.os.fstat', side_effect=other_device):
            with self.assertRaisesRegex(Refused, 'staging_cross_device'):
                check_filesystem(self.live, self.state)
        self.assertFalse((self.state / 'backups').exists())
        self.assertEqual(_live(self.live / 'example'), self.before)

    def test_io_failure_after_retire_is_recovered_without_skill_temps(self):
        plan = self.plan()
        self.approval(plan)
        injected = False
        def fail(stage, root, path):
            nonlocal injected
            if stage == 'before_link' and path == 'example/b.txt' and not injected:
                injected = True
                raise OSError('private-stage publish failure')
        code, entry = self.apply(plan, hook=fail)
        self.assertEqual(code, 6, entry)
        self.assertEqual(_live(self.live / 'example'), self.before)
        self.assertFalse(any(p.is_file() for p in (self.state / 'transactions').rglob('*')))

    def test_cli_rollback_25_hour_old_audit_with_fresh_approval(self):
        from datetime import datetime, timezone
        import contextlib
        import io
        from boxsync.__main__ import main
        self.now -= timedelta(hours=25)
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual(code, 0)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.approval(plan, comment_id=OTHER, rollback_id=entry['audit_id'],
                      created_at=self.now.isoformat())
        out = io.StringIO()
        with patch.dict(os.environ, self.env()), contextlib.redirect_stdout(out):
            code = main(['rollback', '--audit-id', entry['audit_id'], '--approve', 'ACM-931',
                         '--approval-comment', OTHER, '--action', 'rollback', '--base-sha', self.base,
                         '--box-id', 'fixture', '--repo', str(self.repo), '--state-dir', str(self.state),
                         '--fixture-home', str(self.root / 'home'), '--cli-binary', str(self.binary)])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(_live(self.live / 'example'), self.before)

    def test_oversized_old_inode_concurrent_write_keeps_external_inode(self):
        plan = self.plan()
        self.approval(plan)
        handle = os.open(self.live / 'example/a.txt', os.O_WRONLY)
        self.addCleanup(os.close, handle)
        body = b'External large retained bytes.\n' * 20000
        injected = False
        def race(stage, root, path):
            nonlocal injected
            if stage == 'before_link' and path == 'example/a.txt' and not injected:
                os.ftruncate(handle, 0)
                os.write(handle, body)
                injected = True
        code, entry = self.apply(plan, hook=race)
        self.assertEqual(code, 8, entry)
        lost = [p for p in (self.state / 'lost').rglob('*') if p.is_file()]
        self.assertTrue(any(p.stat().st_ino == os.fstat(handle).st_ino and p.read_bytes() == body for p in lost))
        self.assertEqual(_live(self.live / 'example'), self.before)
