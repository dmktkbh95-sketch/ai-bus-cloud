"""Bounded development follow-up ledger. Planning only; never executes code.
Trusted coordinator provides verified completion receipts, not model output.
Separate SQLite connection/database from operational HARU job and approval store.
"""
import re
import sqlite3

# Reviewed, finite DAG: each node may be proposed once per cycle.
NEXT={
    "review_candidate":("regression_gate",),
    "regression_gate":("private_host_check",),
    "private_host_check":("deployment_review",),
    "deployment_review":(),
}
def init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS dev_proposals(
      cycle TEXT NOT NULL, task TEXT NOT NULL, state TEXT NOT NULL
      CHECK(state IN ('proposed','verified','blocked')),
      receipt TEXT, PRIMARY KEY(cycle,task))""")
    con.commit()

def _id(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",value):
        raise ValueError("invalid_cycle")
    return value

def seed(con,cycle):
    _id(cycle)
    with con:
        con.execute("INSERT OR IGNORE INTO dev_proposals VALUES(?,?,'proposed',NULL)",(cycle,"review_candidate"))

def complete(con,cycle,task,receipt,*,verified):
    """Atomically record completion and propose next node. Caller verifies receipt externally.
    No execution or approval grants. Duplicate success is idempotent; mismatch fails closed.
    """
    _id(cycle)
    if task not in NEXT or type(verified) is not bool:
        raise ValueError("invalid_completion")
    if not isinstance(receipt,str) or not re.fullmatch(r"[a-f0-9]{64}",receipt):
        raise ValueError("invalid_receipt_digest")
    con.execute("BEGIN IMMEDIATE")
    try:
        row=con.execute("SELECT state,receipt FROM dev_proposals WHERE cycle=? AND task=?",(cycle,task)).fetchone()
        if row is None: raise ValueError("unproposed_task")
        if row[0]!="proposed":
            if row==( "verified" if verified else "blocked",receipt):
                con.commit()
                return ()
            raise ValueError("conflicting_completion")
        con.execute("UPDATE dev_proposals SET state=?,receipt=? WHERE cycle=? AND task=?",("verified" if verified else "blocked",receipt,cycle,task))
        added=[]
        if verified:
            for nxt in NEXT[task]:
                cur=con.execute("INSERT OR IGNORE INTO dev_proposals VALUES(?,?,'proposed',NULL)",(cycle,nxt))
                if cur.rowcount: added.append(nxt)
        con.commit()
        return tuple(added)
    except BaseException:
        con.rollback()
        raise

def pending(con,cycle):
    _id(cycle)
    return tuple(r[0] for r in con.execute("SELECT task FROM dev_proposals WHERE cycle=? AND state='proposed' ORDER BY task",(cycle,)))
