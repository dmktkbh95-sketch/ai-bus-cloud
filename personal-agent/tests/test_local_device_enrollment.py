import os
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from local_device_enrollment import DeviceEnrollment
OWNER="token_0000000000000001"
OTHER="token_0000000000000002"
CONSENT="a"*64
class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name).resolve()
        self.store=DeviceEnrollment(self.root/"device.sqlite")
    def tearDown(self):self.temp.cleanup()
    def stage(self):return self.store.stage("x86_64",CONSENT)
    def test_enrollment_does_not_authorize_action(self):
        row=self.stage()
        self.assertEqual(row["state"],"pending_owner_binding")
        self.assertIsNone(row["owner"])
        self.assertFalse(row["action_authorized"])
        self.assertFalse(self.store.is_bound(OWNER,row["device_id"]))
        self.assertEqual(self.store.stage("x86_64",CONSENT),row)
        self.assertEqual(self.store.path.stat().st_mode&0o077,0)
    def test_wrong_consent_never_overwrites(self):
        row=self.stage()
        with self.assertRaises(ValueError):self.store.stage("x86_64","b"*64)
        self.assertEqual(self.store.get(),row)
    def test_pairing_requires_verified_owner_and_exact_binding(self):
        row=self.stage(); calls=[]
        def verify(owner,dev,digest):
            calls.append((owner,dev,digest));return False
        self.assertFalse(self.store.bind(OWNER,row["device_id"],verify))
        self.assertEqual(self.store.get()["state"],"pending_owner_binding")
        self.assertEqual(len(calls),1)
        self.assertFalse(self.store.bind(OWNER,"mac_wrong",lambda *_:True))
        self.assertFalse(self.store.is_bound(OWNER,row["device_id"]))
    def test_one_binding_owner_and_revocation(self):
        row=self.stage()
        self.assertTrue(self.store.bind(OWNER,row["device_id"],lambda *_:True))
        self.assertTrue(self.store.is_bound(OWNER,row["device_id"]))
        self.assertFalse(self.store.is_bound(OTHER,row["device_id"]))
        self.assertFalse(self.store.bind(OTHER,row["device_id"],lambda *_:True))
        self.assertFalse(self.store.get()["action_authorized"])
        self.assertFalse(self.store.revoke(OTHER,row["device_id"]))
        self.assertTrue(self.store.revoke(OWNER,row["device_id"]))
        self.assertFalse(self.store.is_bound(OWNER,row["device_id"]))
        self.assertFalse(self.store.bind(OWNER,row["device_id"],lambda *_:True))
    def test_symlink_or_shared_directory_rejected(self):
        target=self.root/"other";target.mkdir(mode=0o755);os.chmod(target,0o755)
        with self.assertRaises(ValueError):DeviceEnrollment(target/"device.sqlite")
        link=self.root/"linked.sqlite";link.symlink_to(self.store.path)
        with self.assertRaises(ValueError):DeviceEnrollment(link)
    def test_invalid_inputs_do_not_create_receipt(self):
        for arch,digest in [("other",CONSENT),("x86_64","raw private")]:
            with self.assertRaises(ValueError):self.store.stage(arch,digest)
        self.assertIsNone(self.store.get())
