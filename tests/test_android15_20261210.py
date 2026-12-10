"""2026-12-10: the game's AppGuard security process crashes on the MuMu Android 12 engine since the Windows 11 26H2
update (SIGSEGV at start, game killed 2 min 20 s later) but runs on the Android 15 engine. The launcher accepts
MuMuPlayerGlobal-15.0-N players and launches them with --version 15."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from swmanager.mumu_launcher import MuMuLauncher, LaunchError


class Engine(unittest.TestCase):
    def account(self, folder, port):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        vm = Path(temp.name) / folder / 'configs/vm_config.json'; vm.parent.mkdir(parents=True)
        vm.write_text(json.dumps({'vm': {'nat': {'port_forward': {'adb': {'host_port': port}}}}}))
        return {'id': 'x', 'vm_config': str(vm), 'serial': f'127.0.0.1:{port}'}

    def test_both_engines_bind_and_launch_with_their_version(self):
        for folder, port, index, version in (('MuMuPlayerGlobal-12.0-2', 16448, '2', '12'),
                                             ('MuMuPlayerGlobal-15.0-3', 16480, '3', '15')):
            with self.subTest(folder=folder):
                calls = []

                def run(args, **kw):
                    calls.append(args)
                    if 'info' in args:
                        return SimpleNamespace(returncode=0, stdout=json.dumps({'is_android_started': False}).encode())
                    if 'get-state' in args: return SimpleNamespace(returncode=0, stdout=b'device')
                    if 'getprop' in args: return SimpleNamespace(returncode=0, stdout=b'1')
                    return SimpleNamespace(returncode=0, stdout=b'ok')
                account = self.account(folder, port)
                launcher = MuMuLauncher({'adb_executable': __file__}, {'mumu_cli': __file__, 'packages': {}}, run=run)
                self.assertEqual(launcher.binding(account), index)
                launcher.prepare_android(account, lambda: True, Mock(), SimpleNamespace(wait=lambda s: False))
                launches = [c for c in calls if 'launch' in c and 'control' in c]
                self.assertEqual(len(launches), 1)
                self.assertEqual(launches[0][launches[0].index('--version') + 1], version)
                self.assertEqual(launches[0][launches[0].index('--vmindex') + 1], index)

    def test_other_engines_are_refused(self):
        launcher = MuMuLauncher({'adb_executable': __file__}, {'mumu_cli': __file__, 'packages': {}}, run=Mock())
        with self.assertRaises(LaunchError):
            launcher.binding(self.account('MuMuPlayerGlobal-9.0-1', 16416))


if __name__ == '__main__':
    unittest.main()
