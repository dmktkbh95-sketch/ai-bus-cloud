"""Durable approved-task admission and fenced leases. No external side effects."""
import sqlite3
from contextlib import closing

class DurableQueue:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as c, c:
            c.execute("CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, state TEXT NOT NULL, token INTEGER NOT NULL DEFAULT 0, worker TEXT, expires INTEGER)")
    def admit(self, tasks, approved_ids, completed_ids, limit=50):
        approved, completed = set(approved_ids), set(completed_ids)
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            ready = c.execute("SELECT count(*) FROM tasks WHERE state='ready'").fetchone()[0]
            added = []
            for task in tasks:
                tid = task["id"]
                if ready >= limit:
                    break
                if tid not in approved or tid in completed or not set(task.get("depends_on", [])).issubset(completed):
                    continue
                if task.get("status", task.get("state")) not in ("Pending", "Ready", "candidate"):
                    continue
                if c.execute("INSERT OR IGNORE INTO tasks(id,state) VALUES(?,'ready')", (tid,)).rowcount:
                    added.append(tid)
                    ready += 1
            return added
    def claim(self, worker, now, ttl=300, max_workers=2):
        if not worker or ttl <= 0 or max_workers <= 0:
            raise ValueError("invalid lease parameters")
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("UPDATE tasks SET state='ready',worker=NULL,expires=NULL WHERE state='leased' AND expires<=?", (now,))
            if c.execute("SELECT count(*) FROM tasks WHERE state='leased'").fetchone()[0] >= max_workers:
                return None
            row = c.execute("SELECT id,token FROM tasks WHERE state='ready' ORDER BY rowid LIMIT 1").fetchone()
            if not row:
                return None
            tid, token = row
            c.execute("UPDATE tasks SET state='leased',token=?,worker=?,expires=? WHERE id=?", (token+1,worker,now+ttl,tid))
            return tid, token+1
    def finish(self, tid, worker, token, now):
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            return c.execute("UPDATE tasks SET state='awaiting_review',worker=NULL,expires=NULL WHERE id=? AND state='leased' AND worker=? AND token=? AND expires>?", (tid,worker,token,now)).rowcount == 1
