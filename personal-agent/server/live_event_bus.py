"""Private loopback live event relay; never dispatches or invokes an AI.

Per-peer tokens supplied independently by operator bind actors. Metadata only;
no prompts, executable commands, provider calls or permission to execute. A
transport ACK is not independent evidence of model identity or completed work.
"""
import argparse
import hmac
import json
import os
import re
import sqlite3
import stat
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import MappingProxyType
from urllib.parse import parse_qs,urlsplit

# Legacy governed handoff peers remain exactly these three. Additional
# advisory peers are never enrolled merely because their name is recognized.
ACTORS=frozenset(('dot','muse','gemini'))
OPTIONAL_ACTORS=frozenset(('bird','perplexity','ollama','nvidia','claude','copilot','pickle'))
SUPPORTED_ACTORS=ACTORS|OPTIONAL_ACTORS
ID=re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')
TOKEN=re.compile(r'[A-Za-z0-9_-]{32,128}\Z')
DIGEST=re.compile(r'[0-9a-f]{64}\Z')
MAX_EVENTS=10000
MAX_BODY=4096
PAGE=50
WAIT=15
FIELDS={'id','to','kind','task','replyTo','digest'}
KINDS={'ping','ack','progress','result','review'}

class Conflict(ValueError):pass


def _unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise ValueError('duplicate_key')
        out[k]=v
    return out


def _id(value):
    if type(value) is not str or not ID.fullmatch(value):raise ValueError('invalid_event_id')
    return value


def _private_path(path):
    path=Path(path)
    if not path.is_absolute() or path.parent.resolve()!=path.parent or path.is_symlink():raise ValueError('private_path_required')
    parent=path.parent.stat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or parent.st_mode&0o077:raise ValueError('private_directory_required')
    if path.exists():
        info=path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1:raise ValueError('private_file_required')
    return path


class LiveEventBus:
    def __init__(self,path,tokens):
        if (type(tokens) is not dict or any(type(k) is not str for k in tokens) or not ACTORS<=set(tokens)<=SUPPORTED_ACTORS or any(type(v) is not str or not TOKEN.fullmatch(v) for v in tokens.values())
                or len(set(tokens.values()))!=len(tokens)):
            raise ValueError('distinct_peer_tokens_required')
        self.tokens=MappingProxyType(dict(tokens));self.path=_private_path(path);self.changed=threading.Condition()
        try:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
        except FileExistsError:pass
        _private_path(self.path)
        with closing(self._db()) as db,db:
            db.execute('''CREATE TABLE IF NOT EXISTS live_events(
              seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,
              sender TEXT NOT NULL,recipient TEXT NOT NULL,kind TEXT NOT NULL,
              task TEXT NOT NULL,reply_to TEXT,digest TEXT)''')

    def _db(self):
        return sqlite3.connect(self.path,timeout=5)

    def authenticate(self,header):
        if type(header) is not str or not header.startswith('Bearer '):return None
        value=header[7:]
        if not TOKEN.fullmatch(value):return None
        return next((actor for actor,token in self.tokens.items() if hmac.compare_digest(token,value)),None)

    @staticmethod
    def _view(row):
        seq,ident,sender,recipient,kind,task,reply,digest=row
        return {'seq':seq,'id':ident,'from':sender,'to':recipient,'kind':kind,'task':task,'replyTo':reply,'digest':digest}

    def publish(self,actor,payload):
        if type(actor) is not str or actor not in self.tokens or type(payload) is not dict or set(payload)!=FIELDS:raise ValueError('invalid_event')
        ident=_id(payload['id']);task=_id(payload['task']);recipient=payload['to'];kind=payload['kind'];reply=payload['replyTo'];digest=payload['digest']
        if type(recipient) is not str or recipient not in self.tokens or recipient==actor or type(kind) is not str or kind not in KINDS:raise ValueError('invalid_event_target')
        if kind=='ping':
            if reply is not None or digest is not None:raise ValueError('invalid_ping')
        else:
            _id(reply)
            if kind=='ack':
                if digest is not None:raise ValueError('invalid_ack')
            elif type(digest) is not str or not DIGEST.fullmatch(digest):raise ValueError('artifact_digest_required')
        expected=(ident,actor,recipient,kind,task,reply,digest)
        with self.changed,closing(self._db()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT * FROM live_events WHERE id=?',(ident,)).fetchone()
            if old:
                if old[1:]!=expected:raise Conflict('event_id_conflict')
                return self._view(old)
            if reply is not None:
                previous=db.execute('SELECT sender,recipient,task,kind,digest FROM live_events WHERE id=?',(reply,)).fetchone()
                allowed_parent='result' if kind=='review' else 'ping'
                if previous is None or previous[:4]!=(recipient,actor,task,allowed_parent):raise Conflict('unbound_reply')
                if kind=='review' and digest==previous[4]:raise Conflict('separate_review_digest_required')
                if kind=='ack' and db.execute("SELECT 1 FROM live_events WHERE reply_to=? AND kind='ack' AND sender=?",(reply,actor)).fetchone():raise Conflict('ack_already_recorded')
            if db.execute('SELECT COUNT(*) FROM live_events').fetchone()[0]>=MAX_EVENTS:raise Conflict('event_capacity')
            db.execute('INSERT INTO live_events(id,sender,recipient,kind,task,reply_to,digest) VALUES(?,?,?,?,?,?,?)',expected)
            row=db.execute('SELECT * FROM live_events WHERE id=?',(ident,)).fetchone()
            db.commit();self.changed.notify_all();return self._view(row)

    def handoff_ack_snapshot(self,actor,offer_id):
        """Trusted local read only, no HTTP route; bound to sender/offer.
        Return at most two ACKs so contradictory evidence cannot be hidden.
        """
        if type(actor) is not str or actor not in ACTORS:raise ValueError('invalid_actor')
        _id(offer_id)
        with closing(self._db()) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            ping=db.execute('SELECT * FROM live_events WHERE id=? AND sender=?',(offer_id,actor)).fetchone()
            if ping is None:return None,[]
            acks=db.execute("SELECT * FROM live_events WHERE reply_to=? AND kind='ack' ORDER BY seq LIMIT 2",(offer_id,)).fetchall()
            return self._view(ping),[self._view(row) for row in acks]

    def read(self,actor,after,wait):
        if type(actor) is not str or actor not in self.tokens or type(after) is not int or not 0<=after<2**63 or type(wait) is not int or not 0<=wait<=WAIT:raise ValueError('invalid_cursor')
        deadline=time.monotonic()+wait
        with self.changed:
            while True:
                with closing(self._db()) as db:
                    rows=db.execute('SELECT * FROM live_events WHERE seq>? AND (sender=? OR recipient=?) ORDER BY seq LIMIT ?',(after,actor,actor,PAGE+1)).fetchall()
                if rows or time.monotonic()>=deadline:
                    events=[self._view(row) for row in rows[:PAGE]]
                    return {'events':events,'nextAfter':events[-1]['seq'] if events else after,'more':len(rows)>PAGE,'executionAuthorized':False}
                self.changed.wait(max(0,deadline-time.monotonic()))


class _Server(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,bus,port):
        self.bus=bus;self.slots=threading.BoundedSemaphore(12)
        super().__init__(('127.0.0.1',port),_Handler)
    def process_request(self,request,client_address):
        if not self.slots.acquire(blocking=False):self.shutdown_request(request);return
        try:super().process_request(request,client_address)
        except BaseException:self.slots.release();raise
    def process_request_thread(self,request,client_address):
        try:super().process_request_thread(request,client_address)
        finally:self.slots.release()


class _Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(20);super().setup()
    def log_message(self,*args):pass
    def _json(self,code,body):
        raw=json.dumps(body,ensure_ascii=True,separators=(',',':')).encode()
        self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def _actor(self):
        if self.headers.get('Host')!=f'127.0.0.1:{self.server.server_address[1]}' or self.headers.get('Origin') is not None:
            self._json(403,{'error':'loopback_only'});return None
        result=self.server.bus.authenticate(self.headers.get('Authorization'))
        if result is None:self._json(401,{'error':'authentication_required'})
        return result
    def do_GET(self):
        actor=self._actor()
        if actor is None:return
        try:
            url=urlsplit(self.path);q=parse_qs(url.query,strict_parsing=True,max_num_fields=2)
            if url.path!='/events' or url.fragment or set(q)!={'after','wait'} or any(len(v)!=1 or not v[0].isascii() or not v[0].isdigit() or len(v[0])>19 for v in q.values()):raise ValueError('invalid_query')
            self._json(200,self.server.bus.read(actor,int(q['after'][0]),int(q['wait'][0])))
        except (ValueError,TypeError,sqlite3.Error):self._json(400,{'error':'invalid_event_query'})
    def do_POST(self):
        actor=self._actor()
        if actor is None:return
        try:
            if self.path!='/events' or self.headers.get('Content-Type')!='application/json' or self.headers.get('Transfer-Encoding') is not None:raise ValueError('invalid_request')
            lengths=self.headers.get_all('Content-Length') or []
            if len(lengths)!=1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0])>5:raise ValueError('invalid_length')
            size=int(lengths[0]);
            if not 0<size<=MAX_BODY:raise ValueError('invalid_length')
            raw=self.rfile.read(size)
            if len(raw)!=size:raise ValueError('incomplete_body')
            payload=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique)
            self._json(201,{'event':self.server.bus.publish(actor,payload),'executionAuthorized':False})
        except Conflict:self._json(409,{'error':'event_conflict'})
        except (ValueError,TypeError,UnicodeError,sqlite3.Error,RecursionError):self._json(400,{'error':'invalid_event'})


def make_server(bus,port=0):
    if type(port) is not int or not 0<=port<=65535:raise ValueError('invalid_port')
    return _Server(bus,port)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--db',required=True);p.add_argument('--peer-token-file',required=True);p.add_argument('--port',type=int,default=0);args=p.parse_args()
    try:
        token_path=_private_path(args.peer_token_file)
        if token_path.stat().st_size>2048:raise ValueError('invalid_token_file')
        tokens=json.loads(token_path.read_text(encoding='utf-8'),object_pairs_hook=_unique)
        bus=LiveEventBus(args.db,tokens)
        with make_server(bus,args.port) as server:
            print('HARU loopback event relay listening on 127.0.0.1:'+str(server.server_address[1]),flush=True)
            server.serve_forever()
    except KeyboardInterrupt:return 0
    except (OSError,ValueError,TypeError,sqlite3.Error):return 2
    return 0

if __name__=='__main__':raise SystemExit(main())
