"""Owner-scoped local device status, read-only, no remote action authority.

Paths are trusted host configuration, not HTTP parameters. Never open a new
database, call the operating system for permissions, expose device IDs or
trust a monitor's action-enabled flag as approval.
"""
from contextlib import closing
import json
import math
import os
from pathlib import Path
import sqlite3
import stat

from local_device_enrollment import OWNER, DEVICE, _private_path

MAX_STATUS=4096
MAX_AGE=15
FIELDS={'v','active','accessibility','screen_recording','remote_action_enabled','time'}


def _report(pairing='unavailable', monitor='unavailable', accessibility=None,
            screen=None, focus='unavailable'):
    return {'ok':True,'pairing':pairing,'monitor':monitor,'accessibility':accessibility,
            'screenRecording':screen,'focus':focus,'remoteActionsEnabled':False,
            'executionAuthorized':False}


def _unique(pairs):
    values={}
    for key,value in pairs:
        if key in values:raise ValueError('duplicate_key')
        values[key]=value
    return values


def _read_monitor(path):
    path=_private_path(path,exists=True)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or
                info.st_mode&0o077 or info.st_nlink!=1 or not 0<info.st_size<=MAX_STATUS):
            raise ValueError('invalid_monitor_file')
        with os.fdopen(fd,'rb',closefd=False) as f:
            raw=f.read(MAX_STATUS+1)
        if len(raw)>MAX_STATUS:raise ValueError('invalid_monitor_file')
    finally:
        os.close(fd)
    data=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique)
    if (type(data) is not dict or set(data)!=FIELDS or type(data['v']) is not int or
            data['v']!=1 or type(data['time']) is not int or not 0<=data['time']<2**62 or
            any(type(data[k]) is not bool for k in ('active','accessibility','screen_recording','remote_action_enabled'))):
        raise ValueError('invalid_monitor_data')
    return data


def read_status(db_path,monitor_path,authenticated_owner,now):
    """Observe only the same configured bound owner; never expose raw records."""
    if type(authenticated_owner) is not str or not OWNER.fullmatch(authenticated_owner):
        return _report()
    if not db_path or not monitor_path:
        return _report(pairing='not_configured')
    if type(now) not in (int,float) or not 0<=now<2**62 or not math.isfinite(now):
        return _report()
    try:
        db_path=_private_path(Path(db_path),exists=True)
        with closing(sqlite3.connect(db_path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.execute('PRAGMA query_only=ON')
            row=db.execute("SELECT device_id,architecture FROM enrollment_v1 WHERE slot=1 AND owner=? AND state='bound'",
                           (authenticated_owner,)).fetchone()
            if (not row or type(row[0]) is not str or not DEVICE.fullmatch(row[0]) or
                    row[1] not in ('x86_64','arm64')):
                return _report()
    except (OSError,ValueError,TypeError,sqlite3.Error,RuntimeError):
        return _report()
    try:
        data=_read_monitor(Path(monitor_path))
    except (OSError,ValueError,TypeError,RuntimeError,UnicodeError,RecursionError):
        return _report(pairing='bound')
    if not 0<=now-data['time']<=MAX_AGE:
        return _report(pairing='bound',monitor='stale')
    if not data['active']:
        return _report(pairing='bound',monitor='stopped')
    return _report(pairing='bound',monitor='fresh',accessibility=data['accessibility'],
                   screen=data['screen_recording'],
                   focus='permission_ready' if data['accessibility'] else 'permission_required')
