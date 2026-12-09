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
