import hashlib
import unittest
from mac_live_setup import patch_bridge,ANCHOR,HOOK
class HookTest(unittest.TestCase):
    def test_patch_exact_only(self):
        src=b"def work():\n    if True:\n        if True:\n            if True:\n"+ANCHOR
        allowed={hashlib.sha256(src).hexdigest()}
        self.assertEqual(patch_bridge(src,allowed),src.replace(ANCHOR,HOOK+ANCHOR))
        with self.assertRaises(ValueError):patch_bridge(src,set())
        with self.assertRaises(ValueError):patch_bridge(src+ANCHOR,allowed)
