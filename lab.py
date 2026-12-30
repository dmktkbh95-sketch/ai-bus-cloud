"""Isolated local-only mock job lane. No provider or HARU operational calls."""
import hashlib, json, re, sqlite3, time, uuid
from contextlib import closing
from urllib.parse import urlparse
class Conflict(Exception): pass
class AuthError(Exception): pass
class LiveUnavailable(Conflict): pass
def validate_config(url):
    if url is None: return
    p=urlparse(url)
    if p.scheme!="http" or p.hostname!="127.0.0.1" or p.username or p.password or p.query or p.fragment or p.port is None or not p.path.startswith("/webhook/"):
        raise ValueError("only explicit loopback n8n webhook allowed")
def canon(obj): return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"))
def digest(obj): return hashlib.sha256(canon(obj).encode()).hexdigest()
class JobStore:
    def __init__(self,path):
        self.path=str(path)
        with closing(self._db()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            job_id TEXT PRIMARY KEY, request_id TEXT UNIQUE, input_hash TEXT, prompt TEXT, kind TEXT,
            status TEXT, created REAL, started REAL, completed REAL, execution_id TEXT,
            attempts INTEGER DEFAULT 0, result TEXT, result_digest TEXT, error TEXT, progress TEXT DEFAULT 'queued')""")
            db.execute("CREATE TABLE IF NOT EXISTS live_runner (id INTEGER PRIMARY KEY CHECK(id=1), heartbeat REAL NOT NULL, providers TEXT NOT NULL DEFAULT '[\"gemini\"]')")
            if "providers" not in {r[1] for r in db.execute("PRAGMA table_info(live_runner)")}:db.execute("ALTER TABLE live_runner ADD COLUMN providers TEXT NOT NULL DEFAULT '[\"gemini\"]'")
    def _db(self):
        db=sqlite3.connect(self.path,timeout=5); db.row_factory=sqlite3.Row
        return db
    def _public(self,r):
        if not r:return None
        result=dict(r); result.pop("prompt",None); result.pop("input_hash",None)
        if result["result"]: result["result"]=json.loads(result["result"])
        return result
    def submit(self,request_id,prompt,kind):
        if not isinstance(request_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",request_id):raise ValueError("invalid request ID")
        if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>4000 or kind not in ("simple","complex","gemini","multi"):raise ValueError("invalid request")
        fingerprint=digest([prompt,kind])
        with closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT * FROM jobs WHERE request_id=?",(request_id,)).fetchone()
            if old:
                if old["input_hash"]!=fingerprint:raise Conflict("request ID already bound")
                return self._public(old)
            if kind in ("gemini","multi"):
                now=time.time()
                self._expire_live(db,now)
                if not self._available(db,now,kind):raise LiveUnavailable("gemini_runner_offline_or_busy")
            identifier=uuid.uuid4().hex
            db.execute("INSERT INTO jobs(job_id,request_id,input_hash,prompt,kind,status,created) VALUES(?,?,?,?,?,'QUEUED',?)",(identifier,request_id,fingerprint,prompt,kind,time.time()))
            return self._public(db.execute("SELECT * FROM jobs WHERE job_id=?",(identifier,)).fetchone())
    def get(self,job_id):
        with closing(self._db()) as db,db:
            self._expire_live(db,time.time())
            return self._public(db.execute("SELECT * FROM jobs WHERE job_id=?",(job_id,)).fetchone())
    @staticmethod
    def _expire_live(db,now):
        db.execute("UPDATE jobs SET status='FAILED',completed=?,progress='failed',error='gemini_runner_unavailable',prompt='' WHERE kind IN ('gemini','multi') AND ((status='QUEUED' AND created<?) OR (status='RUNNING' AND started<?))",(now,now-90,now-120))
    @staticmethod
    def _available(db,now,kind="gemini"):
        row=db.execute("SELECT heartbeat,providers FROM live_runner WHERE id=1").fetchone()
        busy=db.execute("SELECT 1 FROM jobs WHERE kind IN ('gemini','multi') AND status IN ('QUEUED','RUNNING') LIMIT 1").fetchone()
        return bool(row and row[0]>=now-20 and not busy and ({"gemini","chatgpt"} if kind=="multi" else {"gemini"}).issubset(set(json.loads(row[1]))))
    def live_available(self,kind="gemini"):
        with closing(self._db()) as db,db:
            self._expire_live(db,time.time())
            return self._available(db,time.time(),kind)
    def claim_live(self,providers=None):
        providers=["gemini"] if providers is None else providers
        if not isinstance(providers,list) or not providers or any(x not in ("gemini","chatgpt") for x in providers) or len(set(providers))!=len(providers):raise ValueError("invalid providers")
        kinds=["gemini"] if "gemini" in providers else []
        if set(providers)=={"gemini","chatgpt"}:kinds.append("multi")
        with closing(self._db()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            now=time.time();self._expire_live(db,now)
            if db.execute("SELECT 1 FROM jobs WHERE kind IN ('gemini','multi') AND status='RUNNING' LIMIT 1").fetchone():return None
            db.execute("INSERT INTO live_runner(id,heartbeat,providers) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat,providers=excluded.providers",(now,canon(providers)))
            row=db.execute("SELECT job_id,prompt,kind FROM jobs WHERE status='QUEUED' AND kind IN ("+",".join("?" for _ in kinds)+") ORDER BY created LIMIT 1",kinds).fetchone() if kinds else None
            if not row:return None
            eid=uuid.uuid4().hex
            db.execute("UPDATE jobs SET status='RUNNING',started=?,execution_id=?,attempts=attempts+1,progress=?,prompt='' WHERE job_id=?",(now,eid,'multi_agent_review' if row[2]=='multi' else 'gemini_agent_review',row[0]))
            return {"job_id":row[0],"execution_id":eid,"prompt":row[1],"kind":row[2]}
    def finish_live(self,j,e,text):
        if not isinstance(text,str) or not text.strip() or len(text)>12000:raise ValueError("invalid live result")
        result={"job_id":j,"execution_id":e,"mode":"GEMINI_AGENT","roles":[{"role":"gemini_task_review","mode":"GEMINI_AGENT","text":text}]}
        with closing(self._db()) as db,db:
            self._expire_live(db,time.time())
            return db.execute("UPDATE jobs SET status='DONE',completed=?,result=?,result_digest=?,progress='done',prompt='' WHERE job_id=? AND execution_id=? AND status='RUNNING' AND kind='gemini'",(time.time(),canon(result),digest(result),j,e)).rowcount==1
    def finish_multi(self,j,e,results):
        if not isinstance(results,list) or len(results)!=2 or any(not isinstance(r,dict) for r in results):raise ValueError("invalid provider results")
        if {r.get("provider") for r in results}!={"gemini","chatgpt"}:raise ValueError("invalid providers")
        roles=[]
        for r in results:
            provider,status=r["provider"],r.get("status")
            if status not in ("DONE","FAILED"):raise ValueError("invalid provider status")
            text=r.get("text")
            if status=="DONE":
                if not isinstance(text,str) or not text.strip() or len(text.encode())>7000:raise ValueError("invalid result")
            else:text="실행 실패·실제 답변 없음"
            roles.append({"provider":provider,"role":provider+"_task_review","mode":provider.upper()+"_AGENT","status":status,"text":text})
        successes=sum(r["status"]=="DONE" for r in roles)
        state="DONE" if successes==2 else "PARTIAL" if successes==1 else "FAILED"
        result={"job_id":j,"execution_id":e,"mode":"MULTI_AGENT","roles":roles}
        with closing(self._db()) as db,db:
            self._expire_live(db,time.time())
            return db.execute("UPDATE jobs SET status=?,completed=?,result=?,result_digest=?,progress=?,prompt='' WHERE job_id=? AND execution_id=? AND status='RUNNING' AND kind='multi'",(state,time.time(),canon(result),digest(result),state.lower(),j,e)).rowcount==1
    def fail_live(self,j,e):
        with closing(self._db()) as db,db:
            self._expire_live(db,time.time())
            return db.execute("UPDATE jobs SET status='FAILED',completed=?,progress='failed',error='agent_failed',prompt='' WHERE job_id=? AND execution_id=? AND status='RUNNING' AND kind IN ('gemini','multi')",(time.time(),j,e)).rowcount==1
    def claim(self):
        with closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT job_id FROM jobs WHERE status='QUEUED' AND kind NOT IN ('gemini','multi') ORDER BY created LIMIT 1").fetchone()
            if not row:return None
            eid=uuid.uuid4().hex
            db.execute("UPDATE jobs SET status='RUNNING',started=?,execution_id=?,attempts=attempts+1,progress='running' WHERE job_id=?",(time.time(),eid,row[0]))
            return dict(db.execute("SELECT * FROM jobs WHERE job_id=?",(row[0],)).fetchone())
    def progress(self,j,e,stage):
        with closing(self._db()) as db,db:
            return db.execute("UPDATE jobs SET progress=? WHERE job_id=? AND execution_id=? AND status='RUNNING'",(stage,j,e)).rowcount==1
    def finish(self,j,e,result):
        with closing(self._db()) as db, db:
            return db.execute("UPDATE jobs SET status='DONE',completed=?,result=?,result_digest=?,progress='done' WHERE job_id=? AND execution_id=? AND status='RUNNING'",(time.time(),canon(result),digest(result),j,e)).rowcount==1
    def fail(self,j,e,attempts,max_attempts):
        status="QUEUED" if attempts<max_attempts else "FAILED"
        with closing(self._db()) as db,db:
            db.execute("UPDATE jobs SET status=?,completed=?,progress=?,error=? WHERE job_id=? AND execution_id=? AND status='RUNNING'",(status,time.time() if status=="FAILED" else None,status.lower(),"mock_timeout_or_error",j,e))
    def cancel(self,j):
        with closing(self._db()) as db,db:
            db.execute("UPDATE jobs SET status='CANCELED',completed=?,progress='canceled',prompt=CASE WHEN kind IN ('gemini','multi') THEN '' ELSE prompt END WHERE job_id=? AND status IN ('QUEUED','RUNNING')",(time.time(),j))
        return self.get(j)
    def recover(self):
        with closing(self._db()) as db, db:
            db.execute("UPDATE jobs SET status='FAILED',completed=?,progress='failed',error='interrupted_execution',prompt=CASE WHEN kind IN ('gemini','multi') THEN '' ELSE prompt END WHERE status='RUNNING'",(time.time(),))
class MockAdapter:
    def __init__(self,delay=.06): self.delay=delay
    def run(self,prompt,role):
        time.sleep(self.delay)
        return {"role":role,"mode":"MOCK","text":f"[모의 {role}] 실제 AI 추론이 아닌 상태·회신 검증용 샘플입니다."}
class Worker:
    def __init__(self,store,adapter,max_attempts=2,timeout=2):
        self.store,self.adapter,self.max_attempts,self.timeout=store,adapter,max_attempts,timeout
    def step(self):
        from concurrent.futures import ThreadPoolExecutor
        job=self.store.claim()
        if not job:return False
        j,e=job["job_id"],job["execution_id"]
        stages=["answer"] if job["kind"]=="simple" else ["research","verify","synthesize"]
        result=[]
        try:
            start=time.monotonic()
            for role in stages:
                if not self.store.progress(j,e,role):return True
                left=self.timeout-(time.monotonic()-start)
                if left<=0:raise TimeoutError
                pool=ThreadPoolExecutor(max_workers=1)
                future=pool.submit(self.adapter.run,job["prompt"],role)
                try: result.append(future.result(timeout=left))
                finally:pool.shutdown(wait=False,cancel_futures=True)
            self.store.finish(j,e,{"job_id":j,"execution_id":e,"mode":"MOCK","roles":result})
        except Exception:
            self.store.fail(j,e,job["attempts"],self.max_attempts)
        return True
