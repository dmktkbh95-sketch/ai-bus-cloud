"""Owner-private dispatch receipts for a single named local app-focus action.

Reuses the existing one-use RemoteActionGrants and enrollment SQLite. No
listener, generic Lua/shell, application execution, or action grant is created
by this module. A future trusted local Hammerspoon host can use claim and
confirm_claim and must check current permission/stop before the physical action.
"""
from contextlib import closing
import re
import secrets
from mac_remote_oss import prepare_focus,OWNER
from local_device_enrollment import DEVICE
from remote_action_grant import RemoteActionGrants

# Initial restricted backend intentionally supports only the harmless named
# Calculator focus experiment; no dynamic application/command configuration.
LOCAL_BUNDLES=frozenset({"com.apple.calculator"})
DISPATCH_ID=re.compile(r"focus_[0-9a-f]{32}\Z")
DISPATCH_TTL=10
MAX_DISPATCH=5000
OUTCOMES=frozenset({"provider_reported_success","outcome_unknown"})

def _match(p,x):return type(x) is str and p.fullmatch(x) is not None

class LocalFocusDispatch:
    def __init__(self,grants):
        if not isinstance(grants,RemoteActionGrants):raise ValueError("trusted_grants_required")
        self.grants=grants
        self.devices=grants.devices
        with closing(self.devices._db()) as db,db:
            db.execute("""CREATE TABLE IF NOT EXISTS local_focus_dispatch_v1(
              dispatch_id TEXT PRIMARY KEY,owner TEXT NOT NULL,device_id TEXT NOT NULL,
              request_id TEXT NOT NULL,digest TEXT NOT NULL,bundle_id TEXT NOT NULL,
              created_at INTEGER NOT NULL,expires_at INTEGER NOT NULL,
              state TEXT NOT NULL CHECK(state IN ('queued','claimed','executing','expired','blocked','provider_reported_success','outcome_unknown')),
              UNIQUE(owner,device_id,request_id))""")
    def enqueue(self,plan,authenticated_owner,local_device):
        """Atomically spend a grant and record a bounded, named handoff."""
        if type(plan) is not dict:return None
        try:
            expected=prepare_focus(authenticated_owner,local_device,plan.get("request_id"),plan.get("bundle_id"),LOCAL_BUNDLES)
            if plan!=expected or type(plan.get("v")) is not int:return None
            request,digest,bundle=plan["request_id"],plan["digest"],plan["bundle_id"]
            with closing(self.devices._db()) as db,db:
                db.execute("BEGIN IMMEDIATE")
                now=self.grants._time()
                if db.execute("SELECT COUNT(*) FROM local_focus_dispatch_v1").fetchone()[0]>=MAX_DISPATCH:return None
                if db.execute("SELECT 1 FROM local_focus_dispatch_v1 WHERE owner=? AND device_id=? AND request_id=?",
                              (authenticated_owner,local_device,request)).fetchone():return None
                row=db.execute("SELECT expires_at FROM remote_focus_grants_v1 WHERE owner=? AND device_id=? AND request_id=? AND digest=?",
                               (authenticated_owner,local_device,request,digest)).fetchone()
                if row is None:return None
                if not self.grants._consume_in_transaction(db,authenticated_owner,local_device,request,digest,now):return None
                ident="focus_"+secrets.token_hex(16)
                expires=min(row[0],now+DISPATCH_TTL)
                db.execute("INSERT INTO local_focus_dispatch_v1 VALUES(?,?,?,?,?,?,?,?,'queued')",
                           (ident,authenticated_owner,local_device,request,digest,bundle,now,expires))
                return ident
        except Exception:return None
    def claim(self,authenticated_owner,local_device,*,accessibility,stopped):
        """One local consumer; no effect is implied by a claim."""
        return self._claim(authenticated_owner,local_device,accessibility=accessibility,stopped=stopped,exact=None)
    def claim_exact(self,authenticated_owner,local_device,dispatch_id,*,accessibility,stopped):
        """Only the exact approved dispatch, never fallback to another queued action."""
        if not _match(DISPATCH_ID,dispatch_id):return None
        return self._claim(authenticated_owner,local_device,accessibility=accessibility,stopped=stopped,exact=dispatch_id)
    def _claim(self,authenticated_owner,local_device,*,accessibility,stopped,exact):
        if not (_match(OWNER,authenticated_owner) and _match(DEVICE,local_device)) or accessibility is not True or stopped is not False:return None
        try:
            with closing(self.devices._db()) as db,db:
                db.execute("BEGIN IMMEDIATE")
                if not self.grants._is_bound(db,authenticated_owner,local_device):return None
                now=self.grants._time()
                if exact is None:
                    db.execute("UPDATE local_focus_dispatch_v1 SET state='expired' WHERE owner=? AND device_id=? AND expires_at<=? AND state IN ('queued','claimed')",
                               (authenticated_owner,local_device,now))
                else:
                    db.execute("UPDATE local_focus_dispatch_v1 SET state='expired' WHERE owner=? AND device_id=? AND dispatch_id=? AND expires_at<=? AND state IN ('queued','claimed')",
                               (authenticated_owner,local_device,exact,now))
                if exact is None:
                    row=db.execute("""SELECT dispatch_id,bundle_id FROM local_focus_dispatch_v1
                     WHERE owner=? AND device_id=? AND state='queued' AND created_at<=? AND expires_at>?
                     ORDER BY created_at,dispatch_id LIMIT 1""",(authenticated_owner,local_device,now,now)).fetchone()
                else:
                    row=db.execute("""SELECT dispatch_id,bundle_id FROM local_focus_dispatch_v1
                     WHERE owner=? AND device_id=? AND dispatch_id=? AND state='queued' AND created_at<=? AND expires_at>?""",
                                   (authenticated_owner,local_device,exact,now,now)).fetchone()
                if not row or row[1] not in LOCAL_BUNDLES:return None
                count=db.execute("UPDATE local_focus_dispatch_v1 SET state='claimed' WHERE dispatch_id=? AND state='queued'",(row[0],)).rowcount
                return {"dispatch_id":row[0],"bundle_id":row[1]} if count==1 else None
        except Exception:return None
    def confirm_claim(self,authenticated_owner,local_device,dispatch_id,*,accessibility,stopped):
        """Irreversibly spend the claim once immediately before a trusted host effect."""
        if not (_match(OWNER,authenticated_owner) and _match(DEVICE,local_device) and _match(DISPATCH_ID,dispatch_id)):return False
        try:
            with closing(self.devices._db()) as db,db:
                db.execute("BEGIN IMMEDIATE")
                if (accessibility is not True or stopped is not False or
                     not self.grants._is_bound(db,authenticated_owner,local_device)):
                    db.execute("UPDATE local_focus_dispatch_v1 SET state='blocked' WHERE owner=? AND device_id=? AND dispatch_id=? AND state='claimed'",
                               (authenticated_owner,local_device,dispatch_id))
                    return False
                now=self.grants._time()
                db.execute("UPDATE local_focus_dispatch_v1 SET state='expired' WHERE owner=? AND device_id=? AND dispatch_id=? AND state='claimed' AND expires_at<=?",
                           (authenticated_owner,local_device,dispatch_id,now))
                return db.execute("""UPDATE local_focus_dispatch_v1 SET state='executing'
                  WHERE owner=? AND device_id=? AND dispatch_id=? AND bundle_id=?
                  AND state='claimed' AND created_at<=? AND expires_at>?""",
                  (authenticated_owner,local_device,dispatch_id,"com.apple.calculator",now,now)).rowcount==1
        except Exception:return False
    def finish(self,authenticated_owner,local_device,dispatch_id,outcome):
        """Record only host-reported success or unknown outcome, never effect proof."""
        if not (_match(OWNER,authenticated_owner) and _match(DEVICE,local_device) and _match(DISPATCH_ID,dispatch_id)) or type(outcome) is not str or outcome not in OUTCOMES:return False
        try:
            with closing(self.devices._db()) as db,db:
                db.execute("BEGIN IMMEDIATE")
                return db.execute("UPDATE local_focus_dispatch_v1 SET state=? WHERE owner=? AND device_id=? AND dispatch_id=? AND state='executing'",
                                  (outcome,authenticated_owner,local_device,dispatch_id)).rowcount==1
        except Exception:return False
