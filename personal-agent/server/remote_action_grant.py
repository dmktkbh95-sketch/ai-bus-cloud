"""Local one-use, exact action approvals for a bound HARU device.

Use the existing owner-private enrollment SQLite transaction and validated
Hammerspoon focus plan. Only the trusted local host may call issue_focus with
verified explicit user confirmation; model text and shared-bus messages cannot
issue grants. No network route or live action is added here.
"""
from contextlib import closing
import math
import sqlite3
import time
from mac_remote_oss import prepare_focus, OWNER, IDENT
from local_device_enrollment import DEVICE, DIGEST, DeviceEnrollment

MAX_TTL=120
MAX_GRANTS=5000

def _match(p,value):return type(value) is str and p.fullmatch(value) is not None

class RemoteActionGrants:
    def __init__(self,devices,*,clock=time.time):
        if not isinstance(devices,DeviceEnrollment) or not callable(clock):
            raise ValueError("trusted_device_store_required")
        self.devices=devices;self.clock=clock
        with closing(self.devices._db()) as db,db:
            db.execute("""CREATE TABLE IF NOT EXISTS remote_focus_grants_v1(
              owner TEXT NOT NULL, device_id TEXT NOT NULL, request_id TEXT NOT NULL,
              digest TEXT NOT NULL, issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
              used_at INTEGER, PRIMARY KEY(owner,device_id,request_id))""")
    def _time(self):
        value=self.clock()
        if type(value) not in (int,float) or not 0<=value<2**62 or not math.isfinite(value):
            raise ValueError("invalid_local_clock")
        return int(value)
    @staticmethod
    def _is_bound(db,owner,device):
        row=DeviceEnrollment._row(db)
        return bool(row and row["owner"]==owner and row["device_id"]==device and row["state"]=="bound")
    @staticmethod
    def _exists(db,owner,device,request):
        return db.execute("SELECT 1 FROM remote_focus_grants_v1 WHERE owner=? AND device_id=? AND request_id=?",
                          (owner,device,request)).fetchone() is not None
    def issue_focus(self,plan,authenticated_owner,local_device,allowed_bundles,*,verify_confirmation,ttl=60):
        if (type(plan) is not dict or type(ttl) is not int or not 1<=ttl<=MAX_TTL
            or not callable(verify_confirmation)):return False
        try:
            expected=prepare_focus(authenticated_owner,local_device,plan.get("request_id"),
                                   plan.get("bundle_id"),allowed_bundles)
            if plan!=expected:return False
            request,digest=plan["request_id"],plan["digest"]
            self._time()
            with closing(self.devices._db()) as db:
                if not self._is_bound(db,authenticated_owner,local_device) or self._exists(db,authenticated_owner,local_device,request):
                    return False
            # A separate, exact approval by the trusted local host is required.
            if verify_confirmation(authenticated_owner,local_device,request,digest) is not True:return False
            with closing(self.devices._db()) as db,db:
                db.execute("BEGIN IMMEDIATE")
                if not self._is_bound(db,authenticated_owner,local_device) or self._exists(db,authenticated_owner,local_device,request):
                    return False
                count=db.execute("SELECT COUNT(*) FROM remote_focus_grants_v1").fetchone()[0]
                if count>=MAX_GRANTS:return False
                issued=self._time()
                db.execute("INSERT INTO remote_focus_grants_v1 VALUES(?,?,?,?,?,?,NULL)",
                           (authenticated_owner,local_device,request,digest,issued,issued+ttl))
                return True
        except Exception:
            return False
    def consume(self,authenticated_owner,local_device,request,digest):
        """Exactly one consumer; current bound owner and grant checked atomically."""
        if not (_match(OWNER,authenticated_owner) and _match(DEVICE,local_device)
                and _match(IDENT,request) and _match(DIGEST,digest)):
            return False
        try:
            with closing(self.devices._db()) as db,db:
                db.execute("BEGIN IMMEDIATE")
                return self._consume_in_transaction(db,authenticated_owner,local_device,request,digest,self._time())
        except Exception:
            return False
    @classmethod
    def _consume_in_transaction(cls,db,owner,device,request,digest,now):
        """Internal helper: caller holds BEGIN IMMEDIATE on the same private DB."""
        if not cls._is_bound(db,owner,device):return False
        return db.execute("""UPDATE remote_focus_grants_v1 SET used_at=?
         WHERE owner=? AND device_id=? AND request_id=? AND digest=?
         AND used_at IS NULL AND issued_at<=? AND expires_at>?""",
         (now,owner,device,request,digest,now,now)).rowcount==1
