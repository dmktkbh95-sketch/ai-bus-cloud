"""Candidate queue transition adapter for Gemini Sprint 2 schema.
Requires durable_jobs and job_events migrations; not wired to production."""
import json
import sqlite3

def transition(db_path, *, job_id, worker_id, token, revision, now, status, stage, payload=None):
    if status not in ("running","completed","unverified","failed"):
        raise ValueError("unsupported transition")
    with sqlite3.connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("""SELECT user_id,cancel_requested_at FROM durable_jobs
            WHERE job_id=? AND worker_id=? AND fencing_token=? AND revision=?
            AND status='running' AND lease_expires_at>?""",
            (job_id,worker_id,token,revision,now)).fetchone()
        if row is None:
            return False
        if row[1] is not None and status!="unverified":
            return False
        terminal=status!="running"
        data=json.dumps(payload,ensure_ascii=False) if payload is not None else None
        cur=db.execute("""UPDATE durable_jobs SET status=?,stage=?,updated_at=?,
            finished_at=CASE WHEN ? THEN ? ELSE finished_at END,
            lease_expires_at=CASE WHEN ? THEN NULL ELSE lease_expires_at END
            WHERE job_id=? AND worker_id=? AND fencing_token=? AND revision=?
            AND status='running' AND lease_expires_at>?""",
            (status,stage,now,terminal,now,terminal,job_id,worker_id,token,revision,now))
        if cur.rowcount!=1:
            return False
        db.execute("""INSERT INTO job_events(job_id,user_id,status,stage,payload_json,created_at)
            VALUES(?,?,?,?,?,?)""",(job_id,row[0],status,stage,data,now))
        return True
