"""2026-12-10 08:31 account1 (다에): MuMu had booted but its ADB serial stayed 'offline'. The Android wait
loop only repeated 'adb connect' (answer: already connected), so the transport never refreshed and the
start waited out 3 minutes. Now a non-'device' state drops that serial (never kill-server) and connects again.
Same code for all three accounts."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from rta_local.device import MuMuDevice, DeviceError
from swmanager.mumu_launcher import MuMuLauncher


class LauncherOffline(unittest.TestCase):
    def go(self, index, port):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        vm = Path(temp.name) / f'MuMuPlayerGlobal-12.0-{index}/configs/vm_config.json'; vm.parent.mkdir(parents=True)
        vm.write_text(json.dumps({'vm': {'nat': {'port_forward': {'adb': {'host_port': port}}}}}))
        account = {'id': 'x', 'vm_config': str(vm), 'serial': f'127.0.0.1:{port}'}
        calls = []; fresh = [False]

        def run(args, **kw):
            calls.append(args)
            if 'info' in args:
                return SimpleNamespace(returncode=0, stdout=json.dumps({'is_android_started': True, 'player_state': 'start_finished'}).encode())
            if 'disconnect' in args:
                fresh[0] = True; return SimpleNamespace(returncode=0, stdout=b'disconnected')
            if 'get-state' in args:
                return SimpleNamespace(returncode=0, stdout=b'device') if fresh[0] else SimpleNamespace(returncode=1, stdout=b'')
            if 'getprop' in args:
                return SimpleNamespace(returncode=0, stdout=b'1')
            return SimpleNamespace(returncode=0, stdout=b'already connected')
        launcher = MuMuLauncher({'adb_executable': __file__}, {'mumu_cli': __file__, 'packages': {}}, run=run)
        launcher.prepare_android(account, lambda: True, Mock(), SimpleNamespace(wait=lambda s: False))
        return calls, account['serial']

    def test_each_account_drops_only_its_own_offline_serial(self):
        for index, port in ((0, 16384), (1, 16416), (2, 16448)):
            with self.subTest(port=port):
                calls, serial = self.go(index, port)
                drops = [c for c in calls if 'disconnect' in c]
                self.assertEqual(len(drops), 1)
                self.assertEqual(drops[0][-1], serial)
                self.assertFalse(any('kill-server' in c for c in calls))


class DeviceOffline(unittest.TestCase):
    def test_connect_drops_offline_transport_once(self):
        d = MuMuDevice.__new__(MuMuDevice)
        d.serial = '127.0.0.1:16384'; d.timeout = 5; d.check_binding = lambda: None
        answers = {'get-state': [DeviceError('offline'), b'device']}
        seen = []

        def command(args, device=True, timeout=None):
            seen.append(args[0])
            if args[0] == 'get-state':
                v = answers['get-state'].pop(0)
                if isinstance(v, Exception): raise v
                return v
            return b'ok'
        d.command = command
        d.connect()
        self.assertEqual(seen, ['start-server', 'connect', 'get-state', 'disconnect', 'connect', 'get-state'])


if __name__ == '__main__':
    unittest.main()
