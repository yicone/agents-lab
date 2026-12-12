"""Read mount identity from pinned directory descriptors; never probe skills.

A device number identifies backing storage, not a Linux bind mount. Refuse when
mount identity is unavailable rather than guessing that rename/link will work.
"""
import os
import sys

from .approval import Refused

PLATFORM = sys.platform


def _linux_mount_id(fd):
    # fdinfo describes this process's already-open descriptor (including bind
    # mount identity), not an inferred path from a potentially changed tree.
    with open('/proc/self/fdinfo/' + str(fd), encoding='ascii') as handle:
        text = handle.read(4097)
    values = [line.split(':', 1)[1].strip() for line in text.splitlines()
              if line.startswith('mnt_id:')]
    if len(text) > 4096 or len(values) != 1 or not values[0].isdigit() or int(values[0]) <= 0:
        raise ValueError('mount_identity_unavailable')
    return int(values[0])


def _darwin_mount_id(fd):
    # struct statfs64, per the Darwin SDK sys/mount.h. Keep both the kernel's
    # mountpoint and fsid: fsid alone, like st_dev, identifies backing storage.
    import ctypes as c

    class StatFS(c.Structure):
        _fields_ = [('bsize', c.c_uint32), ('iosize', c.c_int32),
                    ('blocks', c.c_uint64), ('bfree', c.c_uint64), ('bavail', c.c_uint64),
                    ('files', c.c_uint64), ('ffree', c.c_uint64), ('fsid', c.c_int32 * 2),
                    ('owner', c.c_uint32), ('type', c.c_uint32), ('flags', c.c_uint32),
                    ('subtype', c.c_uint32), ('fstype', c.c_char * 16),
                    ('mounted_on', c.c_char * 1024), ('mounted_from', c.c_char * 1024),
                    ('flags_ext', c.c_uint32), ('reserved', c.c_uint32 * 7)]

    libc = c.CDLL(None, use_errno=True)
    function = getattr(libc, 'fstatfs64', None) or getattr(libc, 'fstatfs$INODE64', None)
    if function is None:
        raise ValueError('mount_identity_unavailable')
    function.argtypes, function.restype = [c.c_int, c.POINTER(StatFS)], c.c_int
    info = StatFS()
    if function(fd, c.byref(info)) != 0:
        raise OSError(c.get_errno(), 'mount_identity_unavailable')
    mountpoint = bytes(info.mounted_on)
    if not mountpoint.startswith(b'/') or len(mountpoint) >= 1023:
        raise ValueError('mount_identity_unavailable')
    return tuple(info.fsid), mountpoint


def mount_id(fd):
    try:
        if PLATFORM == 'linux':
            return 'linux', _linux_mount_id(fd)
        if PLATFORM == 'darwin':
            return 'darwin', _darwin_mount_id(fd)
    except (OSError, ValueError, UnicodeError, AttributeError):
        pass
    raise Refused('staging_mount_unknown')


def same_mount(target, private):
    if os.fstat(target).st_dev != os.fstat(private).st_dev:
        raise Refused('staging_cross_device')
    if mount_id(target) != mount_id(private):
        raise Refused('staging_cross_mount')
