"""Write a private, atomic status snapshot for a trusted local monitor.

No IPC, action request, permission change, capture, or device authorization.
The caller supplies only observed booleans, a timestamp and a host-configured
private directory. This module is not a network-facing handler or live installer.
"""
import json
import os
from pathlib import Path
import secrets
import stat

from local_remote_capability_status import MAX_STATUS


def _existing(directory):
    try:
        info = os.stat('permissions.json', dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    # Allow replacing the known legacy 0644 status snapshot, but never a
    # writable-by-others, special, multiply-linked or unrelated large file.
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) not in (0o600, 0o644)
            or info.st_nlink != 1 or not 0 < info.st_size <= MAX_STATUS):
        raise ValueError('invalid_existing_monitor')
    return info.st_dev, info.st_ino


def write_monitor(path, *, active, accessibility, screen_recording, now):
    """Atomically replace only permissions.json with mode 0600.

    Existing open readers retain the old complete snapshot. The caller must be
    the trusted local status monitor; the payload can never authorize an action.
    """
    if (any(type(value) is not bool for value in (active, accessibility, screen_recording))
            or type(now) is not int or not 0 <= now < 2**62):
        raise ValueError('invalid_monitor_observation')
    path = Path(path)
    if (not path.is_absolute() or path.name != 'permissions.json'
            or path.parent.resolve(strict=True) != path.parent):
        raise ValueError('private_monitor_path_required')
    data = dict(v=1, active=active, accessibility=accessibility,
                screen_recording=screen_recording, remote_action_enabled=False, time=now)
    raw = json.dumps(data, separators=(',', ':'), sort_keys=True).encode('utf-8')
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temporary = None
    try:
        info = os.fstat(directory)
        current = path.parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or
                (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)):
            raise ValueError('private_monitor_directory_required')
        previous = _existing(directory)
        candidate = '.permissions-' + secrets.token_hex(16)
        fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        temporary = candidate
        with os.fdopen(fd, 'wb') as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        if _existing(directory) != previous:
            raise ValueError('monitor_changed_during_write')
        os.replace(temporary, 'permissions.json', src_dir_fd=directory, dst_dir_fd=directory)
        temporary = None
    finally:
        try:
            if temporary is not None:
                os.unlink(temporary, dir_fd=directory)
        finally:
            os.close(directory)
