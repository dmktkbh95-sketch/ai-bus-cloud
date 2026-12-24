import tempfile
import unittest
from pathlib import Path
from canonical_fact_store import FactStore

class FactStoreTest(unittest.TestCase):
    def test_correction_restart_and_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"facts.db"
            s=FactStore(p)
            self.assertEqual(s.put_verified("u","k","A","fixture","r1",0),1)
            self.assertEqual(s.put_verified("u","k","B","correction","r2",1),2)
            s=FactStore(p)
            self.assertEqual(s.put_verified("u","k","B","correction","r2",1),2)
            self.assertFalse(s.references_current("u",{"k":1}))
            self.assertTrue(s.references_current("u",{"k":2}))
            self.assertFalse(s.references_current("other",{"k":2}))
            with self.assertRaises(ValueError):
                s.put_verified("u","k","C","fixture","r3",1)

    def test_invalid_provenance_and_conflicting_replay(self):
        with tempfile.TemporaryDirectory() as d:
            s=FactStore(Path(d)/"facts.db")
            with self.assertRaises(ValueError):
                s.put_verified("u","k","A","","r1",0)
            self.assertIsNone(s.current("u","k"))
            s.put_verified("u","k","A","fixture","r1",0)
            with self.assertRaises(ValueError):
                s.put_verified("u","k","B","fixture","r1",0)
            self.assertEqual(s.current("u","k")["value"],"A")
            self.assertFalse(s.references_current("u",{}))
            self.assertFalse(s.references_current("u",{"missing":1}))

    def test_concurrent_corrections(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as d:
            s=FactStore(Path(d)/"facts.db")
            s.put_verified("u","k","A","fixture","r1",0)
            def correct(n):
                try:
                    return s.put_verified("u","k",n,"fixture",str(n),1)
                except ValueError:
                    return None
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(correct,[2,3]))
            self.assertEqual(results.count(2),1)
            self.assertEqual(results.count(None),1)
            self.assertEqual(s.current("u","k")["revision"],2)

    def test_lossy_fact_values_cannot_create_or_replay_verified_revisions(self):
        with tempfile.TemporaryDirectory() as d:
            s = FactStore(Path(d) / "facts.db")
            self.assertEqual(s.put_verified("u", "k", {"1": ["A"]}, "fixture", "r1", 0), 1)
            for value in ({1: ["A"]}, {"1": ("A",)}, {"nested": [{None: "B"}]}):
                with self.subTest(value=value):
                    with self.assertRaises(ValueError):
                        s.put_verified("u", "k", value, "fixture", "r2", 1)
                    self.assertEqual(s.current("u", "k")["revision"], 1)
            for value in ({1: ["A"]}, {"1": ("A",)}):
                with self.subTest(replay=value), self.assertRaises(ValueError):
                    s.put_verified("u", "k", value, "fixture", "r1", 0)
            self.assertEqual(s.current("u", "k")["value"], {"1": ["A"]})

    def test_json_facts_round_trip_without_loss(self):
        with tempfile.TemporaryDirectory() as d:
            s = FactStore(Path(d) / "facts.db")
            value = {"nested": [None, True, 5, 1.25, "한글", {"a": []}]}
            self.assertEqual(s.put_verified("u", "k", value, "fixture", "r1", 0), 1)
            self.assertEqual(s.current("u", "k")["value"], value)
