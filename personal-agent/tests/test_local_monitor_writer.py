import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from local_monitor_writer import write_monitor
from local_remote_capability_status import _read_monitor


class MonitorWriterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / 'permissions.json'

    def write(self, **overrides):
        values = dict(active=True, accessibility=True, screen_recording=False, now=100)
        values.update(overrides)
        write_monitor(self.path, **values)

    def test_exact_private_schema_matches_reader(self):
        self.write()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(_read_monitor(self.path), dict(v=1, active=True, accessibility=True,
                         screen_recording=False, remote_action_enabled=False, time=100))
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_atomic_replacement_of_legacy_readable_file(self):
        self.path.write_text('{}')
        self.path.chmod(0o644)
        with self.path.open('rb') as old:
            self.write(now=101)
            self.assertEqual(old.read(), b'{}')
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(_read_monitor(self.path)['time'], 101)

    def test_stopped_monitor_remains_status_only(self):
        self.write(active=False, accessibility=False, screen_recording=True)
        data = _read_monitor(self.path)
        self.assertFalse(data['active'])
        self.assertFalse(data['remote_action_enabled'])

    def test_reject_invalid_values_or_extra_authority(self):
        for args in ({'active':1}, {'accessibility':'true'}, {'screen_recording':None},
                     {'now':True}, {'now':-1}, {'now':2**62}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.write(**args)
        with self.assertRaises(TypeError):
            self.write(remote_action_enabled=True)
        self.assertFalse(self.path.exists())

    def test_reject_wrong_filename_and_insecure_directory(self):
        with self.assertRaises(ValueError):
            write_monitor(self.root/'other.json', active=True, accessibility=True,
                          screen_recording=False, now=100)
        self.root.chmod(0o755)
        try:
            with self.assertRaises(ValueError): self.write()
        finally: self.root.chmod(0o700)
        self.assertFalse(self.path.exists())

    def test_symlink_and_hardlink_are_not_touched(self):
        target = self.root/'target'
        target.write_text('unchanged')
        self.path.symlink_to(target)
        with self.assertRaises(ValueError): self.write()
        self.path.unlink()
        os.link(target, self.path)
        with self.assertRaises(ValueError): self.write()
        self.assertEqual(target.read_text(), 'unchanged')

    def test_reject_symlinked_parent_and_oversized_or_writable_file(self):
        real = self.root/'real'
        real.mkdir(mode=0o700)
        alias = self.root/'alias'
        alias.symlink_to(real, target_is_directory=True)
        with self.assertRaises(ValueError):
            write_monitor(alias/'permissions.json', active=True, accessibility=True,
                          screen_recording=False, now=100)
        self.path.write_bytes(b'x'*4097); self.path.chmod(0o600)
        with self.assertRaises(ValueError): self.write()
        self.path.write_text('unsafe'); self.path.chmod(0o666)
        with self.assertRaises(ValueError): self.write()
        self.assertEqual(self.path.read_text(), 'unsafe')

    def test_failed_replace_preserves_previous_and_cleans_temp(self):
        self.write()
        previous = self.path.read_bytes()
        with patch('local_monitor_writer.os.replace', side_effect=OSError('fixture')):
            with self.assertRaises(OSError): self.write(now=101)
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(list(self.root.iterdir()), [self.path])


if __name__ == '__main__':
    unittest.main()
