import asyncio
import tempfile
import unittest
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from chain_runtime_guard import EffectLedger, guard_stream

class LedgerTests(unittest.TestCase):
    def test_restart_and_fencing(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'effects.db'; a=EffectLedger(p); token=a.reserve('effect1','a'*64);a.close()
            b=EffectLedger(p)
            self.assertIsNone(b.reserve('effect1','a'*64))
            self.assertFalse(b.finish('effect1','f'*64,state='COMMITTED',receipt='b'*64))
            self.assertTrue(b.finish('effect1',token,state='COMMITTED',receipt='b'*64))
            self.assertFalse(b.finish('effect1',token,state='UNVERIFIED'))
            self.assertEqual(b.state('effect1'),'COMMITTED');b.close()
    def test_atomic_concurrent_reservation(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'effects.db'; a=EffectLedger(p);a.close()
            def reserve(_):
                b=EffectLedger(p)
                try:return b.reserve('same','a'*64)
                finally:b.close()
            with ThreadPoolExecutor(max_workers=4) as ex:r=list(ex.map(reserve,range(8)))
            self.assertEqual(sum(x is not None for x in r),1)
    def test_unverified_never_replays(self):
        with tempfile.TemporaryDirectory() as td:
            a=EffectLedger(Path(td)/'effects.db'); t=a.reserve('x','a'*64)
            self.assertTrue(a.finish('x',t,state='UNVERIFIED'));self.assertIsNone(a.reserve('x','b'*64));a.close()

class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def collect(self,up,cancel=None,**kw):
        return [x async for x in guard_stream(up,cancel or asyncio.Event(),timeout=kw.pop('timeout',1),**kw)]
    async def test_slow_chunk_not_cancelled(self):
        async def up():
            await asyncio.sleep(.3);yield 'hello';yield '[DONE]'
        r=await self.collect(up());self.assertEqual([x['event'] for x in r],['delta','done'])
    async def test_early_eof(self):
        async def up():yield 'partial'
        r=await self.collect(up());self.assertEqual(r[-1]['code'],'E_STREAM_EARLY_EOF')
    async def test_timeout(self):
        async def up():
            await asyncio.sleep(.2);yield '[DONE]'
        r=await self.collect(up(),timeout=.02);self.assertEqual(r[-1]['code'],'timeout')
    async def test_cancel_wins(self):
        cancel=asyncio.Event()
        async def up():cancel.set();yield '[DONE]'
        r=await self.collect(up(),cancel);self.assertEqual([x['event'] for x in r],['cancelled'])
    async def test_utf8_budget(self):
        async def up():yield '가나다';yield '[DONE]'
        r=await self.collect(up(),max_bytes=8);self.assertEqual(r[-1]['code'],'E_RESOURCE_BUDGET')
    async def test_invalid_chunk(self):
        async def up():yield {'bad':1}
        r=await self.collect(up());self.assertEqual(r[-1]['code'],'E_CONTRACT')
    async def test_cancel_while_waiting(self):
        cancel=asyncio.Event();closed=[]
        async def up():
            try:await asyncio.sleep(5);yield '[DONE]'
            finally:closed.append(True)
        asyncio.get_running_loop().call_later(.02,cancel.set)
        r=await self.collect(up(),cancel);self.assertEqual(r[-1]['event'],'cancelled');self.assertTrue(closed)
if __name__=='__main__':unittest.main()
