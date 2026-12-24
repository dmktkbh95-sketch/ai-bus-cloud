"""Durable verified fact revisions; external actions must recheck references."""
import sqlite3
import json
from contextlib import closing

class FactStore:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS fact_revisions(
                owner TEXT NOT NULL, key TEXT NOT NULL, revision INTEGER NOT NULL,
                value TEXT NOT NULL, source TEXT NOT NULL, request_id TEXT NOT NULL,
                PRIMARY KEY(owner,key,revision), UNIQUE(owner,request_id))""")

    def put_verified(self, owner, key, value, source, request_id, expected):
        if not all(isinstance(x,str) and x.strip() for x in (owner,key,source,request_id)):
            raise ValueError("missing provenance or identity")
        if type(expected) is not int or expected < 0:
            raise ValueError("invalid expected revision")
        encoded = json.dumps(value, sort_keys=True, allow_nan=False)
        # Reject values JSON would silently coerce (e.g. non-string keys or tuples).
        if json.loads(encoded) != value:
            raise ValueError("lossy fact value")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT key,revision,value,source FROM fact_revisions WHERE owner=? AND request_id=?", (owner,request_id)).fetchone()
            if old:
                if old != (key,expected+1,encoded,source):
                    raise ValueError("idempotency conflict")
                return old[1]
            current = db.execute("SELECT COALESCE(MAX(revision),0) FROM fact_revisions WHERE owner=? AND key=?", (owner,key)).fetchone()[0]
            if current != expected:
                raise ValueError("stale revision")
            db.execute("INSERT INTO fact_revisions VALUES(?,?,?,?,?,?)", (owner,key,current+1,encoded,source,request_id))
            return current+1

    def current(self, owner, key):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT revision,value,source FROM fact_revisions WHERE owner=? AND key=? ORDER BY revision DESC LIMIT 1", (owner,key)).fetchone()
        return None if row is None else {"revision":row[0],"value":json.loads(row[1]),"source":row[2]}

    def references_current(self, owner, references):
        if not isinstance(owner, str) or not owner.strip():
            return False
        if not isinstance(references, dict) or not references:
            return False
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN")
            for key, revision in references.items():
                if not isinstance(key, str) or not key.strip():
                    return False
                if type(revision) is not int or revision < 1:
                    return False
                row = db.execute("SELECT MAX(revision) FROM fact_revisions WHERE owner=? AND key=?", (owner,key)).fetchone()
                if row[0] is None or row[0] != revision:
                    return False
            return True
