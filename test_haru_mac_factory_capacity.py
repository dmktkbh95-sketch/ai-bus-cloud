import pathlib, subprocess, sys, unittest
from unittest import mock
from types import SimpleNamespace

sys.path.insert(0,str(pathlib.Path(__file__).parent/'haru-tools'))
import factory_acceleration as f


class MacCapacity(unittest.TestCase):
    def test_actual_probe_contract(self):
        with mock.patch.object(f.subprocess,'run',side_effect=[
            SimpleNamespace(stdout=str(16*f.GIB)+'\n'),
            SimpleNamespace(stdout='System-wide memory free percentage: 60%\n')]) as run:
            self.assertEqual(f.darwin_available(),16*f.GIB*60//100)
            self.assertEqual(run.call_args_list[0].args[0],['/usr/sbin/sysctl','-n','hw.memsize'])
            self.assertEqual(run.call_args_list[1].args[0],['/usr/bin/memory_pressure','-Q'])

    def test_bad_probe_is_unknown(self):
        for text in ('not reported', 'System-wide memory free percentage: 101%',
                     'System-wide memory free percentage: 40%\nSystem-wide memory free percentage: 90%'):
            with mock.patch.object(f.subprocess,'run',side_effect=[SimpleNamespace(stdout=str(16*f.GIB)),SimpleNamespace(stdout=text)]):
                self.assertIsNone(f.darwin_available())
        with mock.patch.object(f.subprocess,'run',side_effect=subprocess.TimeoutExpired('memory_pressure',3)):
            self.assertIsNone(f.darwin_available())

    def test_mac_scales_to_four_not_twenty(self):
        with mock.patch.object(f.sys,'platform','darwin'),mock.patch.object(f,'darwin_available',return_value=9*f.GIB):
            self.assertEqual(f.capacity(20,cpus=8),4)
            self.assertEqual(f.capacity(4,cpus=2),1)
            self.assertEqual(f.capacity(4,cpus=8,available=2*f.GIB),0)

    def test_unknown_mac_pressure_conservative(self):
        with mock.patch.object(f.sys,'platform','darwin'),mock.patch.object(f,'darwin_available',return_value=None):
            self.assertEqual(f.capacity(4,cpus=8),1)
        with mock.patch.object(f.sys,'platform','darwin'),mock.patch.object(f,'darwin_available',return_value=0):
            self.assertEqual(f.capacity(4,cpus=8),0)

    def test_linux_explicit_capacity_unchanged(self):
        with mock.patch.object(f.sys,'platform','linux'):
            self.assertEqual(f.capacity(8,cpus=12,available=16*f.GIB),8)
