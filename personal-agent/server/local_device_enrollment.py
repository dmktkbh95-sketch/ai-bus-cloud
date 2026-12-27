"""Local device enrollment receipt, separate from remote-action authorization.

This is intentionally not a network pairing service. The trusted host must
verify the actual owner session and obtain an exact pairing approval; a receipt
or remote/model text is not that verification. No hardware identifiers,
credentials, action grants, or provider tokens are stored.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat

OWNER=re.compile(r"token_[0-9a-f]{16}\Z")
DEVICE=re.compile(r"mac_[0-9a-f]{32}\Z")
DIGEST=re.compile(r"[0-9a-f]{64}\Z")

def _match(p,x):return type(x) is str and p.fullmatch(x) is not None

def _private_path(path,*,exists=False):
    path=Path(path)
    if not path.is_absolute() or path.parent.resolve(strict=True)!=path.parent or path.is_symlink():
        raise ValueError("private_local_path_required")
    parent=path.parent.stat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or parent.st_mode&0o077:
        raise ValueError("private_local_directory_required")
    if path.exists() or exists:
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1:
            raise ValueError("private_local_file_required")
    return path

class DeviceEnrollment:
    """Single-device local enrollment; no implicit reset or transfer."""
    def __init__(self,path):
        self.path=_private_path(path)
        try:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
            os.close(fd)
        except FileExistsError:pass
        with closing(self._db()) as db,db:
            db.execute("""CREATE TABLE IF NOT EXISTS enrollment_v1(
                slot INTEGER PRIMARY KEY CHECK(slot=1), device_id TEXT NOT NULL UNIQUE,
                architecture TEXT NOT NULL, consent_digest TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending_owner_binding','bound','revoked')),
                owner TEXT)""")
    def _db(self):
        _private_path(self.path,exists=True)
        return sqlite3.connect(self.path,timeout=5)
    @staticmethod
    def _row(db):
        r=db.execute("SELECT device_id,architecture,consent_digest,state,owner FROM enrollment_v1 WHERE slot=1").fetchone()
        if r is None:return None
        return {"device_id":r[0],"architecture":r[1],"consent_digest":r[2],"state":r[3],
                "owner":r[4],"action_authorized":False}
    def get(self):
        with closing(self._db()) as db:return self._row(db)
    def stage(self,arch,consent_digest):
        """Called only by a trusted local host after device-enrollment approval."""
        if type(arch) is not str or arch not in ("x86_64","arm64") or not _match(DIGEST,consent_digest):
            raise ValueError("invalid_enrollment_metadata")
        with closing(self._db()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            old=self._row(db)
            if old is not None:
                if old["architecture"]!=arch or old["consent_digest"]!=consent_digest:
                    raise ValueError("existing_enrollment_requires_review")
                return old
            db.execute("INSERT INTO enrollment_v1 VALUES(1,?,?,?,'pending_owner_binding',NULL)",
                       ("mac_"+secrets.token_hex(16),arch,consent_digest))
            return self._row(db)
    def bind(self,authenticated_owner,device,verify_pairing):
        """Host verifier must check/consume actual exact owner-session approval.

        This method alone cannot authenticate the owner. It binds one owner
        once, and does not grant any remote-control or TCC permission.
        """
        if not _match(OWNER,authenticated_owner) or not _match(DEVICE,device) or not callable(verify_pairing):
            return False
        with closing(self._db()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            row=self._row(db)
            if not row or row["device_id"]!=device or row["state"]!="pending_owner_binding":
                return False
            binding=hashlib.sha256(json.dumps([row["device_id"],row["consent_digest"],authenticated_owner],
                                             separators=(",",":")).encode()).hexdigest()
            try:approved=verify_pairing(authenticated_owner,device,binding) is True
            except Exception:approved=False
            if not approved:return False
            return db.execute("UPDATE enrollment_v1 SET state='bound',owner=? WHERE slot=1 AND state='pending_owner_binding'",
                              (authenticated_owner,)).rowcount==1
    def is_bound(self,authenticated_owner,device):
        if not _match(OWNER,authenticated_owner) or not _match(DEVICE,device):return False
        row=self.get()
        return bool(row and row["device_id"]==device and row["state"]=="bound" and row["owner"]==authenticated_owner)
    def revoke(self,authenticated_owner,device):
        """Revocation is local and permanent; trusted host supplies owner."""
        if not _match(OWNER,authenticated_owner) or not _match(DEVICE,device):return False
        with closing(self._db()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            return db.execute("UPDATE enrollment_v1 SET state='revoked' WHERE slot=1 AND device_id=? AND owner=? AND state='bound'",
                              (device,authenticated_owner)).rowcount==1
