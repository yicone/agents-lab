"""Same-device bind mounts refuse before plan consumption or backup creation.

Linux fdinfo and EXDEV are simulated on the local test runner; no bind mount,
production path, or real Box is touched. fstat/st_dev are never mocked here.
"""
import errno
import io
import os
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from apply_support import ApplyFixture
from boxsync.approval import Refused
from boxsync.mounts import mount_id
from boxsync.plan import _live
from boxsync.transaction import open_directory


class MountPreflightTests(ApplyFixture):
    @contextmanager
    def mounts(self, *, state_mount=1, skill_mount=1, staging_mount=None):
        real_open, real_rename, real_link = open, os.rename, os.link
        skill_inode = (self.live / 'example').stat().st_ino
        def identity(fd):
            inode = os.fstat(fd).st_ino
            private = {self.state.stat().st_ino}
            private.update(p.stat().st_ino for p in self.state.rglob('*') if p.is_dir())
            staging = self.state / 'transactions'
            if staging_mount is not None and staging.exists() and inode == staging.stat().st_ino:
                return staging_mount
            return state_mount if inode in private else skill_mount if inode == skill_inode else 1
        reads, exdev = [], []
        def opened(path, *args, **kwargs):
            if str(path).startswith('/proc/self/fdinfo/'):
                fd = int(str(path).rsplit('/', 1)[1])
                reads.append(fd)
                return io.StringIO('pos:\t0\nflags:\t0300000\nmnt_id:\t' + str(identity(fd)) + '\n')
            return real_open(path, *args, **kwargs)
        def crossed(function, source, target, **kwargs):
            a, b = kwargs.get('src_dir_fd'), kwargs.get('dst_dir_fd')
            if a is not None and b is not None and identity(a) != identity(b):
                exdev.append(function.__name__)
                raise OSError(errno.EXDEV, 'simulated same-device bind mount')
            return function(source, target, **kwargs)
        with ExitStack() as stack:
            stack.enter_context(patch('boxsync.mounts.PLATFORM', 'linux'))
            stack.enter_context(patch('builtins.open', side_effect=opened))
            stack.enter_context(patch('os.rename', side_effect=lambda a, b, **kw: crossed(real_rename, a, b, **kw)))
            stack.enter_context(patch('os.link', side_effect=lambda a, b, **kw: crossed(real_link, a, b, **kw)))
            yield reads, exdev

    def assert_no_writes_or_consumption(self, plan):
        self.assertEqual(_live(self.live / 'example'), self.before)
        self.assertFalse((self.state / 'backups').exists())
        self.assertFalse((self.state / 'consumed').exists())
        self.assertFalse((self.state / 'transactions').exists())
        self.assertFalse((self.state / 'locked').exists())

    def test_same_st_dev_bind_mount_exdev_refused_by_full_cli_before_backup(self):
        plan = self.plan()
        self.approval(plan, created_at=self.now.isoformat())
        self.assertEqual(self.live.stat().st_dev, self.state.stat().st_dev)
        with self.mounts(state_mount=2) as (reads, exdev):
            code, result = self.cli_apply(plan)
        self.assertEqual(code, 4, result)
        self.assertGreaterEqual(len(reads), 2)
        self.assertEqual(exdev, [])  # Preflight refuses before any cross-mount syscall.
        self.assert_no_writes_or_consumption(plan)

    def test_same_st_dev_nested_skill_bind_mount_refused_before_backup(self):
        plan = self.plan()
        self.approval(plan, created_at=self.now.isoformat())
        self.assertEqual((self.live / 'example').stat().st_dev, self.state.stat().st_dev)
        with self.mounts(skill_mount=2) as (reads, exdev):
            code, result = self.cli_apply(plan)
        self.assertEqual((code, result['reason']), (4, 'staging_cross_mount'))
        self.assertIsNotNone(result['approval'])
        self.assertGreaterEqual(len(reads), 4)
        self.assertEqual(exdev, [])
        self.assert_no_writes_or_consumption(plan)

    def test_matching_mount_id_allows_real_rename_and_link(self):
        plan = self.plan()
        self.approval(plan, created_at=self.now.isoformat())
        with self.mounts() as (reads, exdev):
            code, result = self.cli_apply(plan)
        self.assertEqual(code, 0, result)
        self.assertGreaterEqual(len(reads), 4)
        self.assertEqual(exdev, [])
        self.assertEqual(_live(self.live / 'example'), _live(self.tracked))

    def test_linux_fdinfo_missing_duplicate_or_invalid_mount_identity_refuses(self):
        with open_directory(self.live) as fd:
            for text in ('pos: 0\n', 'mnt_id: 1\nmnt_id: 2\n', 'mnt_id: nope\n',
                         'mnt_id: 0\n', 'mnt_id: 1\n' + 'x' * 4096):
                with self.subTest(text=text[:30]), patch('boxsync.mounts.PLATFORM', 'linux'), \
                        patch('builtins.open', return_value=io.StringIO(text)):
                    with self.assertRaisesRegex(Refused, 'staging_mount_unknown'):
                        mount_id(fd)
            with patch('boxsync.mounts.PLATFORM', 'linux'), \
                    patch('builtins.open', side_effect=PermissionError()):
                with self.assertRaisesRegex(Refused, 'staging_mount_unknown'):
                    mount_id(fd)

    def test_unreadable_mount_identity_full_cli_does_not_consume_approval(self):
        plan = self.plan()
        self.approval(plan, created_at=self.now.isoformat())
        with patch('boxsync.mounts.PLATFORM', 'linux'), \
                patch('boxsync.mounts._linux_mount_id', side_effect=PermissionError()):
            code, result = self.cli_apply(plan)
        self.assertEqual(code, 4, result)
        self.assert_no_writes_or_consumption(plan)

    def test_existing_transactions_bind_mount_refused_before_backup(self):
        plan = self.plan()
        self.approval(plan, created_at=self.now.isoformat())
        (self.state / 'transactions').mkdir(mode=0o700)
        with self.mounts(staging_mount=2) as (reads, exdev):
            code, result = self.cli_apply(plan)
        self.assertEqual(code, 4, result)
        self.assertEqual(exdev, [])
        self.assertEqual(list((self.state / 'transactions').iterdir()), [])
        self.assertFalse((self.state / 'backups').exists())
        self.assertFalse((self.state / 'consumed').exists())
        self.assertEqual(_live(self.live / 'example'), self.before)

    def test_same_device_fixture_reproduces_exdev_injection(self):
        # Prove the syscall fault model independently on disposable files outside
        # workflows; the application must reject before reaching these calls.
        probe = self.live / 'mount-probe'
        probe.write_bytes(b'disposable mount fault fixture')
        with self.mounts(state_mount=2), open_directory(self.live) as target, open_directory(self.state) as private:
            self.assertEqual(os.fstat(target).st_dev, os.fstat(private).st_dev)
            for function, source, destination in ((os.rename, 'mount-probe', 'moved'),
                                                   (os.link, 'mount-probe', 'linked')):
                with self.subTest(destination=destination), self.assertRaises(OSError) as caught:
                    function(source, destination, src_dir_fd=target, dst_dir_fd=private)
                self.assertEqual(caught.exception.errno, errno.EXDEV)
        self.assertEqual(probe.read_bytes(), b'disposable mount fault fixture')
        probe.unlink()
