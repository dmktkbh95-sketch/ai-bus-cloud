"""T16/T29 development-only durable mailbox.
No network transport, model calls, execution, operational approvals or deployment.
An authenticated coordinator must supply actor identity independently of messages.
Only reviewed development task kinds are represented. Lease fencing protects records,
not external effects; expired work is marked for review, never automatically replayed.
"""
import hashlib
import re
import secrets
import sqlite3
from dev_followup import NEXT

AGENTS=frozenset(("gpt","gemini","deepseek","buddy","groq"))
# An expired worker might still be running. Review-required slots are not freed
# automatically; independent reconciliation is needed before resuming capacity.
MAX_UNRESOLVED=2
MAX_TOTAL_LEASE_SECONDS=3600
def _id(v):
    if not isinstance(v,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",v):
        raise ValueError("invalid_id")
    return v
def _actor(v):
    if v not in AGENTS: raise ValueError("unknown_actor")
    return v
def _time(v):
    if type(v) is not int or not 0<=v<=10**12: raise ValueError("invalid_time")
    return v
def _digest(v):
    if not isinstance(v,str) or not re.fullmatch(r"[a-f0-9]{64}",v): raise ValueError("invalid_digest")
    return v
def _token_hash(v):
    if not isinstance(v,str) or not re.fullmatch(r"[a-f0-9]{64}",v): raise ValueError("invalid_lease")
    return hashlib.sha256(v.encode("ascii")).hexdigest()

def init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS dev_mailbox(
      cycle TEXT NOT NULL, task TEXT NOT NULL, sender TEXT NOT NULL, recipient TEXT NOT NULL,
      candidate_digest TEXT NOT NULL, state TEXT NOT NULL
      CHECK(state IN ('queued','leased','submitted','review_required')),
      lease_hash TEXT, lease_until INTEGER, result_digest TEXT,
      PRIMARY KEY(cycle,task))""")
    cols={r[1] for r in con.execute("PRAGMA table_info(dev_mailbox)")}
    if "leased_at" not in cols:
        con.execute("ALTER TABLE dev_mailbox ADD COLUMN leased_at INTEGER")
    con.commit()

def offer(con,cycle,task,recipient,candidate_digest,*,actor):
    """Trusted coordinator only. Requires a pending node in the existing ledger.
    The ledger and mailbox must share the same dedicated development DB.
    """
    if _actor(actor)!="gpt": raise PermissionError("coordinator_required")
    _id(cycle); _actor(recipient); _digest(candidate_digest)
    if recipient==actor: raise ValueError("self_assignment_forbidden")
    if task not in NEXT: raise ValueError("unknown_task")
    con.execute("BEGIN IMMEDIATE")
    try:
        existing=con.execute("SELECT sender,recipient,candidate_digest FROM dev_mailbox WHERE cycle=? AND task=?",(cycle,task)).fetchone()
        if existing is not None:
            if existing!=(actor,recipient,candidate_digest): raise ValueError("conflicting_offer")
            con.commit(); return False
        row=con.execute("SELECT state FROM dev_proposals WHERE cycle=? AND task=?",(cycle,task)).fetchone()
        if row!=("proposed",): raise ValueError("not_pending")
        con.execute("INSERT INTO dev_mailbox(cycle,task,sender,recipient,candidate_digest,state) VALUES(?,?,?,?,?,'queued')",(cycle,task,actor,recipient,candidate_digest))
        con.commit(); return True
    except BaseException:
        con.rollback(); raise

def _expire(con,now):
    con.execute("UPDATE dev_mailbox SET state='review_required',lease_hash=NULL,lease_until=NULL WHERE state='leased' AND (lease_until<=? OR NOT EXISTS (SELECT 1 FROM dev_proposals p WHERE p.cycle=dev_mailbox.cycle AND p.task=dev_mailbox.task AND p.state='proposed'))",(now,))

def claim(con,*,actor,now,lease_seconds=300):
    _actor(actor); _time(now)
    if type(lease_seconds) is not int or not 1<=lease_seconds<=900: raise ValueError("invalid_lease_duration")
    con.execute("BEGIN IMMEDIATE")
    try:
        _expire(con,now)
        unresolved=con.execute("SELECT COUNT(*) FROM dev_mailbox WHERE state IN (\'leased\',\'review_required\')").fetchone()[0]
        if unresolved>=MAX_UNRESOLVED:
            con.commit(); return None
        row=con.execute("""SELECT m.cycle,m.task,m.candidate_digest FROM dev_mailbox m
          JOIN dev_proposals p ON p.cycle=m.cycle AND p.task=m.task
          WHERE m.recipient=? AND m.state='queued' AND p.state='proposed'
          ORDER BY m.cycle,m.task LIMIT 1""",(actor,)).fetchone()
        if row is None:
            con.commit(); return None
        token=secrets.token_hex(32)
        cur=con.execute("UPDATE dev_mailbox SET state='leased',lease_hash=?,lease_until=?,leased_at=? WHERE cycle=? AND task=? AND state='queued'",(_token_hash(token),now+lease_seconds,now,row[0],row[1]))
        if cur.rowcount!=1: raise ValueError("claim_conflict")
        con.commit()
        return {"cycle":row[0],"task":row[1],"candidate_digest":row[2],"lease_token":token,"lease_until":now+lease_seconds}
    except BaseException:
        con.rollback(); raise

def heartbeat(con,cycle,task,token,*,actor,now,lease_seconds=300):
    _id(cycle); _actor(actor); _time(now); h=_token_hash(token)
    if type(lease_seconds) is not int or not 1<=lease_seconds<=900: raise ValueError("invalid_lease_duration")
    with con:
        _expire(con,now)
        cur=con.execute("""UPDATE dev_mailbox SET lease_until=MIN(MAX(lease_until,?),leased_at+?)
          WHERE cycle=? AND task=? AND recipient=? AND state='leased' AND lease_hash=? AND lease_until>? AND leased_at IS NOT NULL AND lease_until<leased_at+?""",
          (now+lease_seconds,MAX_TOTAL_LEASE_SECONDS,cycle,task,actor,h,now,MAX_TOTAL_LEASE_SECONDS))
        return cur.rowcount==1

def submit(con,cycle,task,token,result_digest,*,actor,now):
    """Store artifact digest only; never claim execution success or advance ledger."""
    _id(cycle); _actor(actor); _time(now); h=_token_hash(token); _digest(result_digest)
    with con:
        _expire(con,now)
        cur=con.execute("""UPDATE dev_mailbox SET state='submitted',result_digest=?,lease_hash=NULL,lease_until=NULL
          WHERE cycle=? AND task=? AND recipient=? AND state='leased' AND lease_hash=? AND lease_until>?""",
          (result_digest,cycle,task,actor,h,now))
        return cur.rowcount==1

def status(con,cycle,*,actor,now):
    if _actor(actor)!="gpt": raise PermissionError("coordinator_required")
    _id(cycle); _time(now)
    with con:
        _expire(con,now)
        return tuple(con.execute("SELECT task,recipient,state,result_digest FROM dev_mailbox WHERE cycle=? ORDER BY task",(cycle,)))

def review_submission(con,cycle,task,result_digest,receipt,*,actor,verified):
    """Trusted independent coordinator only. Bind review to the submitted artifact
    and advance the development ledger atomically. This is not execution or an
    operational approval. Caller must verify the receipt independently.
    """
    if _actor(actor)!="gpt": raise PermissionError("coordinator_required")
    _id(cycle); _digest(result_digest); _digest(receipt)
    if task not in NEXT or type(verified) is not bool: raise ValueError("invalid_review")
    if receipt==result_digest: raise ValueError("independent_receipt_required")
    con.execute("BEGIN IMMEDIATE")
    try:
        row=con.execute("SELECT state,result_digest,recipient FROM dev_mailbox WHERE cycle=? AND task=?",(cycle,task)).fetchone()
        if row is None or row[:2]!=("submitted",result_digest) or row[2]==actor:
            raise ValueError("independent_submission_required")
        prior=con.execute("SELECT state,receipt FROM dev_proposals WHERE cycle=? AND task=?",(cycle,task)).fetchone()
        target="verified" if verified else "blocked"
        if prior==(target,receipt):
            con.commit(); return ()
        if prior!=("proposed",None): raise ValueError("conflicting_review")
        con.execute("UPDATE dev_proposals SET state=?,receipt=? WHERE cycle=? AND task=?",(target,receipt,cycle,task))
        added=[]
        if verified:
            for nxt in NEXT[task]:
                cur=con.execute("INSERT OR IGNORE INTO dev_proposals VALUES(?,?,'proposed',NULL)",(cycle,nxt))
                if cur.rowcount: added.append(nxt)
        con.commit()
        return tuple(added)
    except BaseException:
        con.rollback(); raise
