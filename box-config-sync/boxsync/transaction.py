"""Descriptor-relative file transactions. External bytes always win recovery.

Holding directory descriptors avoids following replaced ancestor symlinks. This
is not a directory-atomic update and does not defeat a hostile same-UID process.
"""
import os
from pathlib import Path
import stat
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl

from .approval import Refused
from .mounts import same_mount
from .plan import (_sha, _private_dir as _make_private, _write, canonical,
                   _artifact_info, _artifact_read)
from .policy import MAX_FILE_BYTES, Policy
from .safe_io import UnsafeIO, open_directory as safe_directory, read_at, read_file, _signature
from .secrets_scan import contains_secret


@contextmanager
def open_directory(path):
    # safe_io translates errors raised inside its body. Preserve transaction I/O
    # errno/exception types while still using its component-wise safe open.
    cm = safe_directory(path)
    fd = cm.__enter__()
    try:
        yield fd
    finally:
        cm.__exit__(None, None, None)


class Concurrent(Exception):
    pass


@contextmanager
def locked(state):
    with open_directory(state) as parent:
        _artifact_info(os.fstat(parent), directory=True)
        fd = os.open('apply.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=parent)
        try:
            _artifact_info(os.fstat(fd))
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refused('apply_busy') from None
            yield
        finally:
            os.close(fd)


def private_directory(path):
    _make_private(path)
    with open_directory(path.parent) as fd:
        os.fsync(fd)


def private_write(path, data):
    _write(path, data)
    with open_directory(path.parent) as fd:
        os.fsync(fd)


def relative(path):
    if (not isinstance(path, str) or not path or path.startswith('/')
            or any(p in ('', '.', '..') for p in path.split('/'))
            or Path(path).name == 'profile.json'
            or Policy().denied_path(path) or contains_secret(path)):
        raise Refused('unsafe_path')
    return path


def mkdirs(root, relative_path, created):
    """Only make missing directories; return pinned parent fd via caller."""
    path = root
    for segment in Path(relative_path).parts:
        path = path / segment
        with open_directory(path.parent) as fd:
            try:
                os.mkdir(segment, 0o700, dir_fd=fd)
                created.append(path)
                os.fsync(fd)
            except FileExistsError:
                pass
        with open_directory(path):
            pass


def _bytes(fd):
    before = os.fstat(fd)
    if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_FILE_BYTES:
        raise Concurrent()
    os.lseek(fd, 0, os.SEEK_SET)
    body = os.read(fd, MAX_FILE_BYTES + 1)
    if len(body) > MAX_FILE_BYTES or _signature(before) != _signature(os.fstat(fd)):
        raise Concurrent()
    return body


def preserve(state, audit_id, data):
    private_directory(state / 'lost')
    dest = state / 'lost' / audit_id
    private_directory(dest)
    private_write(dest / str(uuid.uuid4()), data)


def preserve_staged(staging, name, state, audit_id):
    """Retain the inode itself when an external writer may still hold its fd.

    This also preserves oversized/unstable external writes without reading them
    through the ordinary workflow size limit.
    """
    private_directory(state / 'lost')
    dest = state / 'lost' / audit_id
    private_directory(dest)
    with open_directory(dest) as lost:
        os.link(name, str(uuid.uuid4()), src_dir_fd=staging, dst_dir_fd=lost, follow_symlinks=False)
        os.fsync(lost)


def mark_locked(state, ids):
    private_directory(state / 'locked')
    for name in ids:
        relative(name)
        path = state / 'locked' / name
        if not os.path.lexists(path):
            private_write(path, b'concurrent_or_incomplete_recovery\n')


def check_filesystem(root, state, paths=()):
    """Require the same mount before approval consumption/backup/target writes.

    Check all existing destination parents too: a skill or reference directory
    may itself be a bind mount. Missing parents inherit their nearest existing
    ancestor's mount; no directory or probe file is created during preflight.
    """
    root = Path(root)
    with open_directory(root) as target, open_directory(state) as private:
        same_mount(target, private)
        # An existing transactions directory can itself be a bind mount.
        try:
            with open_directory(Path(state) / 'transactions') as staging:
                same_mount(target, staging)
        except UnsafeIO as exc:
            if exc.state != 'absent':
                raise
        parents = {Path(relative(path)).parent for path in paths}
        for parent in parents:
            while str(parent) != '.':
                try:
                    with open_directory(root / parent) as destination:
                        same_mount(destination, private)
                    break
                except UnsafeIO as exc:
                    if exc.state != 'absent':
                        raise
                    parent = parent.parent


def write_file(root, path, before, after, state, audit_id, changed, *, hook=None):
    """Publish by exclusive link from private staging, never a skill temp file.

    For updates, move the checked old inode into private staging before linking
    the replacement. The target can briefly be absent; a competing creator wins
    the exclusive link and is never overwritten. This is not atomic replacement.
    """
    relative(path)
    try:
        check_filesystem(root, state)
    except Refused:
        raise OSError('staging_mount_changed') from None
    scratch = state / 'transactions'
    private_directory(scratch)
    scratch = scratch / audit_id
    private_directory(scratch)
    dest = root / path
    with open_directory(dest.parent) as parent, open_directory(scratch) as staging:
        try:
            same_mount(parent, staging)
        except Refused:
            raise OSError('staging_mount_changed') from None
        old = None
        staged = 'new-' + str(uuid.uuid4())
        retired = 'old-' + str(uuid.uuid4())
        moved = False
        index = None
        cleanup_retired = True
        try:
            if before is not None:
                try:
                    old = os.open(dest.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                except OSError:
                    raise Concurrent() from None
                sig = os.fstat(old)
                if sig.st_nlink != 1 or _bytes(old) != before:
                    raise Concurrent()
            else:
                try:
                    os.stat(dest.name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise Concurrent()
            if after is not None:
                fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=staging)
                with os.fdopen(fd, 'wb') as out:
                    out.write(after)
                    out.flush()
                    os.fsync(out.fileno())
                os.fsync(staging)
            if old is not None:
                named = os.stat(dest.name, dir_fd=parent, follow_symlinks=False)
                if _signature(sig) != _signature(os.fstat(old)) or (sig.st_dev, sig.st_ino) != (named.st_dev, named.st_ino):
                    raise Concurrent()
            if hook:
                hook('before_install', root, path)
            if old is not None:
                os.rename(dest.name, retired, src_dir_fd=parent, dst_dir_fd=staging)
                moved = True
                index = len(changed)
                changed.append((root, path, before, None))
                os.fsync(staging)
                os.fsync(parent)
                info = os.stat(retired, dir_fd=staging, follow_symlinks=False)
                if (info.st_dev, info.st_ino) != (sig.st_dev, sig.st_ino):
                    external = read_at(staging, retired)
                    if external.state == 'observed':
                        preserve(state, audit_id, external.data)
                    try:
                        os.link(retired, dest.name, src_dir_fd=staging, dst_dir_fd=parent, follow_symlinks=False)
                    except FileExistsError:
                        pass
                    raise Concurrent()
            if after is not None:
                if hook:
                    hook('before_link', root, path)
                try:
                    os.link(staged, dest.name, src_dir_fd=staging, dst_dir_fd=parent, follow_symlinks=False)
                except FileExistsError:
                    external = read_at(parent, dest.name)
                    if external.state == 'observed':
                        preserve(state, audit_id, external.data)
                    raise Concurrent() from None
                if index is None:
                    changed.append((root, path, before, after))
                else:
                    changed[index] = (root, path, before, after)
                os.unlink(staged, dir_fd=staging)
            os.fsync(parent)
            if hook:
                hook('after_install', root, path)
            if old is not None:
                # rename changes ctime. Bytes, size and mtime still identify an
                # external write to the held old inode across the publish window.
                post = os.fstat(old)
                body = _bytes(old)
                if (post.st_size, post.st_mtime_ns, _sha(body)) != (sig.st_size, sig.st_mtime_ns, _sha(before)):
                    preserve(state, audit_id, body)
                    raise Concurrent()
            current = read_at(parent, dest.name)
            if (after is None and current.state != 'absent') or (after is not None and
                    (current.state != 'observed' or current.data != after)):
                if current.state == 'observed':
                    preserve(state, audit_id, current.data)
                raise Concurrent()
        finally:
            # Even a link/I/O failure must not discard external old-inode bytes.
            try:
                if moved and old is not None:
                    try:
                        external_changed = _bytes(old) != before
                    except Concurrent:
                        external_changed = True
                    if external_changed:
                        # If preservation fails, keep the retired file in private
                        # staging rather than unlinking the only remaining name.
                        cleanup_retired = False
                        preserve_staged(staging, retired, state, audit_id)
                        cleanup_retired = True
                        raise Concurrent()
            finally:
                if old is not None:
                    os.close(old)
                for name in (staged, retired) if cleanup_retired else (staged,):
                    try:
                        os.unlink(name, dir_fd=staging)
                    except FileNotFoundError:
                        pass
                os.fsync(staging)


def recover(changed, state, audit_id, *, hook=None):
    failed, conflicts = False, []
    for root, path, before, after in reversed(changed):
        try:
            current = read_at_path(root, path)
            if current != after:
                if current is not None:
                    preserve(state, audit_id, current)
                conflicts.append(path)
                continue
            write_file(root, path, after, before, state, audit_id, [], hook=hook)
        except (OSError, UnsafeIO, Concurrent):
            failed = True
    return failed, conflicts


def read_at_path(root, path):
    value = read_file(root, path)
    if value.state == 'absent':
        return None
    if value.state != 'observed':
        raise Concurrent()
    return value.data


def prune(created):
    for path in reversed(created):
        with open_directory(path.parent) as parent:
            try:
                os.rmdir(path.name, dir_fd=parent)
            except OSError:
                pass  # Never delete external files to clean up a directory.


def backup(state, plan, audit_id, pairs):
    private_directory(state / 'backups')
    dest = state / 'backups' / plan['plan_id']
    private_directory(dest)
    dest = dest / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ-') + audit_id)
    private_directory(dest)
    records = []
    for index, (item, before, after) in enumerate(pairs):
        for file in item['files']:
            body = (before or {}).get(file['path'])
            alias = str(len(records))
            if body is not None:
                private_write(dest / alias, body)
                if _artifact_read(dest, alias, MAX_FILE_BYTES) != body:
                    raise OSError('backup_readback')
            records.append({'target_id': item['target_id'], 'path': file['path'],
                            'sha256': _sha(body), 'bytes': None if body is None else len(body),
                            'blob': None if body is None else alias})
    value = canonical({'schema': 'boxsync-backup/v1', 'files': records})
    private_write(dest / 'backup-manifest.json', value)
    if _artifact_read(dest, 'backup-manifest.json', 4 * 1024 * 1024) != value:
        raise OSError('backup_readback')
    return str(dest.relative_to(state))
