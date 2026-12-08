"""Isolated approval consumption prototype; trusted server must issue records.
Not a replacement for the existing production approval ledger."""
import sqlite3
from credential_policy import Grant, authorize

def consume(conn, approval_id, *, principal, account, job, revision, destination, purpose, now):
    """Use a dedicated SQLite connection; caller supplies authenticated principal.
    Return opaque credential reference only after atomic consumption."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row=conn.execute("""SELECT owner,account,credential_ref,site,purpose,expires_at,revoked
            FROM credential_approvals WHERE id=? AND job=? AND revision=?
            AND state='approved'""",(approval_id,job,revision)).fetchone()
        if row is None:
            return None
        grant=Grant(*row)
        if not authorize(grant,user_id=principal,account_id=account,destination=destination,
                         purpose=purpose,now=now,approved=True):
            return None
        cur=conn.execute("UPDATE credential_approvals SET state='consumed' WHERE id=? AND state='approved'",(approval_id,))
        return grant.credential_ref if cur.rowcount==1 else None

def init_prototype(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS credential_approvals(
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, account TEXT NOT NULL,
        credential_ref TEXT NOT NULL, site TEXT NOT NULL, purpose TEXT NOT NULL,
        expires_at REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0,
        job TEXT NOT NULL, revision INTEGER NOT NULL, state TEXT NOT NULL)""")
    conn.commit()
