"""Isolated chain execution primitives; no tools, network or deployment authority.
Use a dedicated SQLite DB; trusted caller verifies external receipts independently.
"""
import asyncio
import hashlib
import math
import re
import secrets
import sqlite3
from contextlib import suppress

SHA = re.compile(r'[a-f0-9]{64}')
KEY = re.compile(r'[A-Za-z0-9_.:-]{1,160}')

class EffectLedger:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=5)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables - {'effect_guard'}:
            self.db.close()
            raise ValueError('dedicated_database_required')
        self.db.execute('''CREATE TABLE IF NOT EXISTS effect_guard(
          effect_key TEXT PRIMARY KEY, payload_digest TEXT NOT NULL,
          fence_hash TEXT NOT NULL, state TEXT NOT NULL
          CHECK(state IN ('RESERVED','COMMITTED','UNVERIFIED')), receipt TEXT)''')
        self.db.commit()

    def reserve(self, key, payload_digest):
        if not isinstance(key,str) or not KEY.fullmatch(key) or not isinstance(payload_digest,str) or not SHA.fullmatch(payload_digest):
            raise ValueError('invalid_effect')
        token = secrets.token_hex(32)
        with self.db:
            result = self.db.execute("INSERT OR IGNORE INTO effect_guard VALUES(?,?,?,'RESERVED',NULL)",
              (key,payload_digest,hashlib.sha256(token.encode()).hexdigest()))
            if result.rowcount != 1:
                return None
        return token

    def finish(self, key, token, *, state, receipt=None):
        if state not in ('COMMITTED','UNVERIFIED') or not isinstance(token,str) or not SHA.fullmatch(token):
            raise ValueError('invalid_finish')
        if state == 'COMMITTED' and (not isinstance(receipt,str) or not SHA.fullmatch(receipt)):
            raise ValueError('verified_receipt_required')
        if state == 'UNVERIFIED' and receipt is not None:
            raise ValueError('unexpected_receipt')
        with self.db:
            return self.db.execute("UPDATE effect_guard SET state=?,receipt=? WHERE effect_key=? AND fence_hash=? AND state='RESERVED'",
                (state,receipt,key,hashlib.sha256(token.encode()).hexdigest())).rowcount == 1

    def state(self,key):
        row=self.db.execute('SELECT state FROM effect_guard WHERE effect_key=?',(key,)).fetchone()
        return row[0] if row else None

    def close(self):
        self.db.close()

async def guard_stream(upstream, cancel, *, timeout, max_bytes=65536):
    """Guard normalized text chunks; '[DONE]' is the trusted parser's end marker.
    One in-flight read; no polling cancellation. Monotonic deadline, bounded output,
    cancellation wins over a simultaneous terminal read. No full-text accumulation.
    Caller must own upstream and supply an asyncio.Event in this event loop.
    A transport that ignores cancellation is outside this contract; caller must
    enforce an external process/transport deadline. Never treat partial as success.
    """
    if type(timeout) not in (int,float) or not math.isfinite(timeout) or timeout<=0 or type(max_bytes) is not int or not 1<=max_bytes<=1048576:
        raise ValueError('invalid_stream_limits')
    loop=asyncio.get_running_loop(); deadline=loop.time()+timeout
    reader=None; stop=asyncio.create_task(cancel.wait()); count=0
    try:
        while True:
            remaining=deadline-loop.time()
            if cancel.is_set():
                yield {'event':'cancelled','bytes':count}; return
            if remaining<=0:
                yield {'event':'error','code':'timeout','bytes':count}; return
            reader=asyncio.ensure_future(upstream.__anext__())
            done,_=await asyncio.wait({reader,stop},timeout=remaining,return_when=asyncio.FIRST_COMPLETED)
            if cancel.is_set():
                yield {'event':'cancelled','bytes':count}; return
            if reader not in done or loop.time()>=deadline:
                yield {'event':'error','code':'timeout','bytes':count}; return
            try:
                piece=reader.result()
            except StopAsyncIteration:
                yield {'event':'error','code':'E_STREAM_EARLY_EOF','bytes':count}; return
            except Exception:
                yield {'event':'error','code':'upstream_error','bytes':count}; return
            reader=None
            if not isinstance(piece,str):
                yield {'event':'error','code':'E_CONTRACT','bytes':count}; return
            if piece=='[DONE]':
                yield {'event':'done','bytes':count}; return
            try:
                size=len(piece.encode('utf-8'))
            except UnicodeError:
                yield {'event':'error','code':'E_CONTRACT','bytes':count}; return
            if count+size>max_bytes:
                yield {'event':'error','code':'E_RESOURCE_BUDGET','bytes':count}; return
            count+=size
            yield {'event':'delta','text':piece,'bytes':count}
    finally:
        for task in (reader,stop):
            if task is not None and not task.done():task.cancel()
        for task in (reader,stop):
            if task is not None:
                with suppress(asyncio.CancelledError,Exception):await task
        close=getattr(upstream,'aclose',None)
        if close is not None:
            with suppress(Exception):await close()
