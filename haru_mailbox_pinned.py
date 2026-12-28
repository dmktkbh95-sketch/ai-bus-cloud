"""Pinned-directory primitives for the HARU mailbox gate.

Directory TOCTOU defence: every path component is opened
O_NOFOLLOW|O_DIRECTORY chained by dir_fd from the filesystem root, so
a symlink at ANY component (parent or final) is rejected and each
directory inode is pinned. Writes through the pinned fd always land
in the pinned inode, never in a directory later substituted at the
path (POSIX dir_fd semantics). identity_intact() re-resolves the
path and compares dev/ino so callers can fail closed if the path was
replaced at any point.

Callers whose legitimate path contains a symlinked prefix (e.g.
macOS /tmp -> /private/tmp, /var -> /private/var) must pass the
resolved real path; silently following symlinks is not an option.

PinnedJsonStore applies the same pinning to ledger/registry storage:
all file operations are dir_fd-relative with O_NOFOLLOW, the flock
is taken on the pinned fd, saves rename within the pinned inode
only, and identity is re-checked on entry and exit. A substituted
directory or symlinked store file fails closed (StoreConflict).

Stdlib only. No network, no telegram sending.
"""
import fcntl
import json
import os
import stat
import threading
import uuid

MAX_STORE_BYTES = 4 * 1024 * 1024


class StoreConflict(Exception):
    pass


class PinnedDir:
    """Directory pinned inode-by-inode from the filesystem root."""

    def __init__(self, path, create_final=False):
        raw_path = os.fspath(path)
        if not isinstance(raw_path, str) or not os.path.isabs(raw_path):
            raise ValueError("absolute_directory_required")
        self.path = os.path.abspath(raw_path)
        parts = [p for p in self.path.split(os.sep) if p]
        fd = os.open(os.sep, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for i, part in enumerate(parts):
                last = i == len(parts) - 1
                try:
                    nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY
                                  | os.O_NOFOLLOW, dir_fd=fd)
                except FileNotFoundError:
                    if not (last and create_final):
                        raise
                    os.mkdir(part, 0o700, dir_fd=fd)
                    nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY
                                  | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = nxt
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd
        st = os.fstat(fd)
        self.identity = (st.st_dev, st.st_ino)

    def identity_intact(self):
        """Path still resolves to the pinned inode (no replacement)."""
        try:
            probe = PinnedDir(self.path)
        except OSError:
            return False
        try:
            return probe.identity == self.identity
        finally:
            probe.close()

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class PinnedJsonStore:
    """JSON dict store inside a pinned directory.

    directory must be a real (non-symlink) absolute path; name is a
    bare filename. The final directory component is created if
    absent. First-record-wins semantics are the caller's; this is
    storage with fail-closed identity/symlink handling.
    """

    def __init__(self, directory, name):
        if (not isinstance(name, str) or not name or os.sep in name
                or name in (".", "..")):
            raise StoreConflict("invalid_store_name")
        raw_directory = os.fspath(directory)
        if not isinstance(raw_directory, str) or not os.path.isabs(raw_directory):
            raise StoreConflict("absolute_directory_required")
        self.directory = os.path.abspath(raw_directory)
        self.name = name
        self._pinned = PinnedDir(self.directory, create_final=True)
        # flock on the shared pinned fd does not serialize threads
        # sharing this instance (same open file description); an
        # instance lock covers reads and transactions alike.
        self._lock = threading.RLock()

    def close(self):
        self._pinned.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _check_identity(self):
        if not self._pinned.identity_intact():
            raise StoreConflict("store_directory_replaced")

    def _load_locked(self):
        self._check_identity()
        try:
            fd = os.open(self.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=self._pinned.fd)
        except FileNotFoundError:
            return {}
        except OSError:
            raise StoreConflict("store_unreadable")  # symlink: fail closed
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode)
                    or info.st_size > MAX_STORE_BYTES):
                raise StoreConflict("store_corrupt")
            raw = b""
            while len(raw) <= MAX_STORE_BYTES:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                raw += chunk
        finally:
            os.close(fd)
        if len(raw) > MAX_STORE_BYTES:
            raise StoreConflict("store_corrupt")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise StoreConflict("store_corrupt")
        if not isinstance(data, dict):
            raise StoreConflict("store_corrupt")
        return data

    def _save_locked(self, data):
        self._check_identity()
        payload = json.dumps(data, sort_keys=True).encode("utf-8")
        if len(payload) > MAX_STORE_BYTES:
            # Refuse before replacing: publishing an oversized
            # snapshot would make every prior record unreadable.
            raise StoreConflict("store_too_large")
        tmp = ".store-" + uuid.uuid4().hex + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | os.O_NOFOLLOW, 0o600, dir_fd=self._pinned.fd)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            # Rename within the pinned inode only; a path substitution
            # cannot redirect this into the substitute directory.
            os.rename(tmp, self.name, src_dir_fd=self._pinned.fd,
                      dst_dir_fd=self._pinned.fd)
            os.fsync(self._pinned.fd)
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=self._pinned.fd)
            except OSError:
                pass
            raise
        self._check_identity()

    def transact(self, fn):
        """fn(data_dict) -> result; mutate dict to persist. If fn
        raises StoreConflict, nothing is saved. Cooperating writers
        serialize on the pinned directory flock and reload under it,
        so stale instances cannot overwrite each other."""
        with self._lock:
            return self._transact_locked(fn)

    def _transact_locked(self, fn):
        self._check_identity()
        fcntl.flock(self._pinned.fd, fcntl.LOCK_EX)
        try:
            data = self._load_locked()
            before = json.dumps(data, sort_keys=True)
            result = fn(data)
            if json.dumps(data, sort_keys=True) != before:
                self._save_locked(data)
            self._check_identity()
            return result
        finally:
            fcntl.flock(self._pinned.fd, fcntl.LOCK_UN)

    def read(self):
        with self._lock:
            self._check_identity()
            fcntl.flock(self._pinned.fd, fcntl.LOCK_SH)
            try:
                return self._load_locked()
            finally:
                fcntl.flock(self._pinned.fd, fcntl.LOCK_UN)
