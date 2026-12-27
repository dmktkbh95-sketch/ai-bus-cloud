"""Isolated queue v2: no replay after uncertain effects; no operational authority.
Use a NEW private database, not a migration of the existing live queue.
Each method owns a transaction; one connection per worker/thread.
"""
import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import time
from pathlib import Path

ID = re.compile(r'[A-Za-z0-9_-]{1,64}')
SHA = re.compile(r'[a-f0-9]{64}')
ACTIVE = ('RUNNING', 'REVIEW_REQUIRED', 'HANDED_OFF')

def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)

def _validate_payload(v, depth=0):
    if depth>16: raise ValueError('invalid_payload')
    if v is None or type(v) is bool or type(v) is int: return
    if type(v) is float:
        if not math.isfinite(v): raise ValueError('invalid_payload')
        return
    if type(v) is str:
        if any(0xD800<=ord(c)<=0xDFFF for c in v): raise ValueError('invalid_payload')
        return
    if type(v) is list:
        for x in v: _validate_payload(x, depth+1)
        return
    if type(v) is dict:
        for k,x in v.items():
            if type(k) is not str: raise ValueError('invalid_payload')
            _validate_payload(k, depth+1); _validate_payload(x, depth+1)
        return
    raise ValueError('invalid_payload')

class FencedQueue:
    def __init__(self, path):
        self.conn = sqlite3.connect(path, timeout=5)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('PRAGMA synchronous=FULL')
        self.conn.execute('PRAGMA busy_timeout=5000')
        tables={r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables-{'queue_v2'}:
            self.conn.close()
            raise ValueError('dedicated_v2_database_required')
        self.conn.execute('''CREATE TABLE IF NOT EXISTS queue_v2(
          id TEXT PRIMARY KEY, payload TEXT NOT NULL, priority INTEGER NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('QUEUED','RUNNING','REVIEW_REQUIRED',
          'SUCCEEDED','DEAD_LETTER','HANDED_OFF')), attempts INTEGER NOT NULL DEFAULT 0,
          owner TEXT, fence TEXT, deadline REAL, receipt TEXT, failure TEXT)''')
        self.conn.commit()

    def _tx(self, fn):
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            out=fn(); self.conn.commit(); return out
        except BaseException:
            self.conn.rollback(); raise

    def enqueue(self, ident, payload, priority):
        if not isinstance(ident,str) or not ID.fullmatch(ident) or type(priority) is not int or not 0<=priority<=3:
            raise ValueError('invalid_task')
        if type(payload) is not dict: raise ValueError('invalid_payload')
        _validate_payload(payload)
        try:
            raw=canonical(payload)
        except (TypeError,ValueError,UnicodeError) as e:
            raise ValueError('invalid_payload') from e
        if len(raw.encode())>65536: raise ValueError('payload_too_large')
        def op():
            prior=self.conn.execute('SELECT payload,priority FROM queue_v2 WHERE id=?',(ident,)).fetchone()
            if prior:
                if prior!=(raw,priority): raise ValueError('task_conflict')
                return False
            self.conn.execute("INSERT INTO queue_v2(id,payload,priority,status) VALUES(?,?,?,'QUEUED')",(ident,raw,priority))
            return True
        return self._tx(op)

    def _expire(self, now):
        return self.conn.execute("UPDATE queue_v2 SET status='REVIEW_REQUIRED',failure='lease_expired' WHERE status='RUNNING' AND deadline<=?",(now,)).rowcount

    def claim(self, owner, lease_sec=90):
        if not isinstance(owner,str) or not ID.fullmatch(owner) or type(lease_sec) not in (int,float) or not math.isfinite(lease_sec) or not 1<=lease_sec<=900:
            raise ValueError('invalid_lease')
        def op():
            now=time.time(); self._expire(now)
            # Unknown effects retain the single slot, never automatically replay.
            if self.conn.execute("SELECT 1 FROM queue_v2 WHERE status IN ('RUNNING','REVIEW_REQUIRED','HANDED_OFF') LIMIT 1").fetchone(): return None
            row=self.conn.execute("SELECT id,payload,attempts FROM queue_v2 WHERE status='QUEUED' ORDER BY priority,rowid LIMIT 1").fetchone()
            if not row: return None
            ident,raw,attempts=row; token=secrets.token_hex(32)
            self.conn.execute("UPDATE queue_v2 SET status='RUNNING',attempts=?,owner=?,fence=?,deadline=? WHERE id=? AND status='QUEUED'",(attempts+1,owner,token,now+lease_sec,ident))
            return {'task_id':ident,'payload':json.loads(raw),'owner':owner,'fence':token,'attempts':attempts+1}
        return self._tx(op)

    def finish(self, ident, owner, fence, *, status, receipt=None, failure=None):
        if status not in ('SUCCEEDED','DEAD_LETTER','HANDED_OFF','REVIEW_REQUIRED'):
            raise ValueError('invalid_status')
        if status in ('SUCCEEDED','HANDED_OFF') and (not isinstance(receipt,str) or not SHA.fullmatch(receipt)):
            raise ValueError('receipt_required')
        def op():
            now=time.time(); self._expire(now)
            return self.conn.execute("UPDATE queue_v2 SET status=?,receipt=?,failure=?,deadline=NULL WHERE id=? AND owner=? AND fence=? AND status='RUNNING' AND deadline>?",(status,receipt,failure,ident,owner,fence,now)).rowcount==1
        return self._tx(op)

    def state(self, ident):
        row=self.conn.execute('SELECT status,attempts FROM queue_v2 WHERE id=?',(ident,)).fetchone()
        return row

    def close(self): self.conn.close()


def verify_manifest(manifest_bytes, trusted_sha, root):
    """The trusted digest must come from an independent reviewed release, not input.
    Strictly verifies named files in an immutable staging directory. No deploy.
    """
    if not isinstance(trusted_sha,str) or not SHA.fullmatch(trusted_sha) or hashlib.sha256(manifest_bytes).hexdigest()!=trusted_sha:
        raise ValueError('manifest_not_trusted')
    try:
        entries=json.loads(manifest_bytes)['artifact_manifest']
    except (ValueError,TypeError,KeyError):
        return {'all_valid':False,'files':[('<manifest>','MALFORMED')]}
    if not isinstance(entries,list) or not 1<=len(entries)<=256: raise ValueError('invalid_manifest')
    root=Path(root).resolve(strict=True); seen=set(); results=[]
    for e in entries:
        if not isinstance(e,dict) or set(e)!={'file','sha256','bytes'}:
            results.append(('<malformed>','MALFORMED')); continue
        name=e['file']; expected=e['sha256']; size=e['bytes']
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}',name) or name.lower() in seen or not isinstance(expected,str) or not SHA.fullmatch(expected) or type(size) is not int or not 0<=size<=16*1024*1024:
            results.append((name if isinstance(name,str) else '<malformed>','MALFORMED')); continue
        seen.add(name.lower()); p=root/name
        try:
            # O_NONBLOCK: a FIFO/device must not block open() forever waiting
            # for a writer; regular files are unaffected. O_NOFOLLOW keeps
            # symlink rejection. Non-regular files are refused via fstat.
            fd=os.open(p, os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
        except OSError:
            results.append((name,'MISSING_OR_UNSAFE')); continue
        try:
            with os.fdopen(fd,'rb') as fh:
                info=os.fstat(fh.fileno())
                if not stat.S_ISREG(info.st_mode):
                    results.append((name,'MISSING_OR_UNSAFE')); continue
                if info.st_size!=size:
                    results.append((name,'MISMATCH')); continue
                data=fh.read(size+1)
        except OSError:
            results.append((name,'MISSING_OR_UNSAFE')); continue
        if len(data)!=size:
            results.append((name,'MISMATCH')); continue
        actual=hashlib.sha256(data).hexdigest()
        results.append((name,'OK' if actual==expected else 'MISMATCH'))
    return {'all_valid':all(s=='OK' for _,s in results),'files':results}


def recovery_advice(failure_code):
    """No invented context, no estimate halving, no retry or execution."""
    return {'E_DRIFT':'REQUEST_VERIFIED_CONTEXT', 'E_RESOURCE_BUDGET':'REMEASURE_WITH_REAL_TOKEN_LIMIT',
            'E_CONTRACT':'REVIEW_CONTRACT'}.get(failure_code,'RECONCILE_EFFECTS')
