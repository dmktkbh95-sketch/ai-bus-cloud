import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from local_device_enrollment import DeviceEnrollment
import local_pairing_host as pairing
import app

OWNER="token_0000000000000001"
OTHER="token_0000000000000002"

class PairingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name).resolve()/"device.sqlite"
        self.store=DeviceEnrollment(self.path)
        self.staged=self.store.stage("x86_64","a"*64)
    def tearDown(self):self.tmp.cleanup()
    def yes(self,prompt):
        self.assertNotIn(self.staged["device_id"],prompt)
        self.assertNotIn(OWNER,prompt)
        return re.search(r"PAIR [0-9a-f]{12}",prompt).group()
    def pair(self,owner=OWNER,terminal=True,confirm=None):
        return pairing.pair_configured_local_owner(self.path,owner,local_console=terminal,
                                                  confirm=confirm or self.yes)
    def test_require_actual_configured_owner_and_local_console(self):
        for owner,console in (("local",True),(OWNER,False),(None,True)):
            with self.subTest(owner=owner,console=console):
                self.assertIn(self.pair(owner,console)["state"],("configured_owner_required","local_console_required"))
                self.assertEqual(self.store.get()["state"],"pending_owner_binding")
    def test_explicit_local_challenge_binds_but_never_authorizes(self):
        out=self.pair()
        self.assertEqual(out["state"],"bound")
        self.assertTrue(self.store.is_bound(OWNER,self.staged["device_id"]))
        self.assertFalse(self.store.is_bound(OTHER,self.staged["device_id"]))
        self.assertFalse(out["action_authorized"])
        self.assertNotIn("device_id",out)
    def test_decline_or_eof_leaves_pending(self):
        self.assertEqual(self.pair(confirm=lambda prompt:"no")["state"],"confirmation_cancelled")
        self.assertEqual(self.pair(confirm=lambda prompt:"아니오")["state"],"confirmation_cancelled")
        def eof(_):raise EOFError
        self.assertEqual(self.pair(confirm=eof)["state"],"confirmation_cancelled")
        self.assertEqual(self.store.get()["state"],"pending_owner_binding")
    def test_existing_owner_cannot_be_replaced(self):
        self.pair()
        self.assertEqual(self.pair(OTHER)["state"],"binding_not_available")
        self.assertTrue(self.store.is_bound(OWNER,self.staged["device_id"]))
    def test_missing_database_is_not_created(self):
        missing=self.path.with_name("missing.sqlite")
        out=pairing.pair_configured_local_owner(missing,OWNER,local_console=True,confirm=self.yes)
        self.assertEqual(out["state"],"enrollment_unavailable")
        self.assertFalse(missing.exists())
        corrupt=self.path.with_name("corrupt.sqlite");corrupt.write_bytes(b"not a database");corrupt.chmod(0o600)
        out=pairing.pair_configured_local_owner(corrupt,OWNER,local_console=True,confirm=self.yes)
        self.assertEqual(out["state"],"enrollment_unavailable")
    def test_app_cli_no_server_network_or_worker(self):
        with patch.object(app,"auth_token",return_value="configured"),patch.object(app,"conversation_owner",return_value=OWNER),patch.object(app,"configured_host",return_value="127.0.0.1"),patch.object(pairing,"local_console_available",return_value=True),patch.object(pairing,"pair_configured_local_owner",return_value={"state":"bound","action_authorized":False}) as handler,patch.object(app,"init_db",side_effect=AssertionError("db must not start")),patch.object(app.worker,"maybe_start",side_effect=AssertionError("worker must not start")):
            self.assertEqual(app.main(["--pair-local-device",str(self.path)]),0)
            handler.assert_called_once()
    def test_cli_no_token_or_bad_arguments_fails_before_open(self):
        with patch.object(app,"auth_token",return_value=""),patch.object(pairing,"pair_configured_local_owner",side_effect=AssertionError("must not open")):
            self.assertEqual(app.main(["--pair-local-device",str(self.path)]),2)
            self.assertEqual(app.main(["--pair-local-device"]),2)
