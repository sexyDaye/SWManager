"""2026-12-13 다에 (user "하나가 자꾸 안켜지네 확인해서 조치해줘"). Design 19 / 37, 2026-12-13 sections. Every account.

MuMu instance 4 reported 'start_finished' while its process was not responding and ADB stayed 'offline'; both
startups failed and the account stayed paused adb_disconnected. Now only that instance is restarted:
- startup helper: Android not ready VM_STALL_SECONDS after the wait began -> restart_vm once, keep waiting.
- stall recovery: paused adb_disconnected ADB_LOST_SECONDS with ADB still not ready -> instance restart + relogin."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from swmanager import stall_recovery as sr
from swmanager.mumu_launcher import MuMuLauncher, LaunchError

NOWAIT = SimpleNamespace(wait=lambda s: False)


class FakeMuMu:
    """MuMu CLI + adb + tasklist/taskkill for one hung instance (index 4, pid 25416)."""
    def __init__(self, ignores_shutdown=True, tasklist='"MuMuNxDevice.exe","25416","Console","1","262,264 K"', flat=False):
        self.flat = flat   # 2026-12-16: the real CLI prints the instance itself for one --vmindex
        self.calls = []
        self.running = True
        self.hung = True
        self.ignores_shutdown = ignores_shutdown
        self.tasklist = tasklist

    def __call__(self, args, capture_output=True, timeout=None, creationflags=0):
        self.calls.append(args)
        out, code = '', 0
        if 'info' in args:
            info = {'is_process_started': self.running, 'pid': 25416 if self.running else None,
                    'player_state': 'start_finished' if self.running else 'stopped'}
            out = json.dumps(dict(info, index='4') if self.flat else {'4': info})
        elif 'control' in args and args[-1] == 'shutdown':
            if not self.ignores_shutdown:
                self.running = False
        elif 'control' in args and args[-1] == 'launch':
            self.running, self.hung = True, False
        elif args[0] == 'tasklist':
            out = self.tasklist
        elif args[0] == 'taskkill':
            self.running = False
        elif 'get-state' in args:
            out, code = ('device', 0) if (self.running and not self.hung) else ('', 1)
        elif 'getprop' in args:
            out = '1'
        return SimpleNamespace(returncode=code, stdout=out.encode())


class Launcher(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        cfg_path = tmp / 'MuMuPlayerGlobal-12.0-4' / 'configs' / 'vm_config.json'
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(json.dumps({'vm': {'nat': {'port_forward': {'adb': {'host_port': 16512}}}}}), encoding='utf8')
        (tmp / 'mumu-cli.exe').write_text('x'); (tmp / 'adb.exe').write_text('x')
        self.account = {'id': 'account1', 'serial': '127.0.0.1:16512', 'vm_config': str(cfg_path)}
        self.cfg = {'adb_executable': str(tmp / 'adb.exe')}
        self.settings = {'mumu_cli': str(tmp / 'mumu-cli.exe'), 'android_ready_timeout_seconds': 180}

    def launcher(self, fake):
        l = MuMuLauncher(self.cfg, self.settings, run=fake)
        l.VM_STALL_SECONDS = 0
        return l

    def test_hung_instance_is_restarted_once_then_android_ready(self):
        fake = FakeMuMu()
        steps = []
        self.launcher(fake).prepare_android(self.account, lambda: True, lambda p, d: steps.append(d), NOWAIT)
        names = [a[0] if a[0] in ('tasklist', 'taskkill') else a[-1] for a in fake.calls]
        self.assertEqual(names.count('shutdown'), 1)
        self.assertIn(['taskkill', '/PID', '25416', '/F'], fake.calls)
        self.assertEqual(names.count('launch'), 1)
        self.assertIn('단말 응답 없음 · 그 단말만 다시 켜는 중', steps)
        for args in fake.calls:   # only instance 4 is controlled
            if 'control' in args:
                self.assertEqual(args[args.index('--vmindex') + 1], '4')

    def test_flat_info_output_still_ends_the_hung_player(self):
        # 2026-12-16 08:2x 칸다소바: real 'info --vmindex N' output is flat; it was read as 'not started'.
        fake = FakeMuMu(flat=True)
        self.launcher(fake).prepare_android(self.account, lambda: True, lambda p, d: None, NOWAIT)
        self.assertIn(['taskkill', '/PID', '25416', '/F'], fake.calls)
        names = [a[-1] for a in fake.calls if 'control' in a]
        self.assertEqual(names, ['shutdown', 'launch'])

    def test_parse_info_both_shapes(self):
        flat = json.dumps({'index': '3', 'pid': 20288, 'is_process_started': True})
        keyed = json.dumps({'3': {'pid': 20288, 'is_process_started': True}})
        for text in (flat, keyed):
            self.assertEqual(MuMuLauncher.parse_info(text, '3').get('pid'), 20288)
        self.assertEqual(MuMuLauncher.parse_info(flat, '4'), {})

    def test_clean_shutdown_needs_no_kill(self):
        fake = FakeMuMu(ignores_shutdown=False)
        self.launcher(fake).restart_vm(self.account, NOWAIT)
        self.assertFalse(any(a[0] == 'taskkill' for a in fake.calls))
        self.assertTrue(fake.running and not fake.hung)

    def test_kill_refused_when_the_pid_is_not_a_mumu_player(self):
        fake = FakeMuMu(tasklist='"notepad.exe","25416","Console","1","9,000 K"')
        with self.assertRaises(LaunchError):
            self.launcher(fake).restart_vm(self.account, NOWAIT)
        self.assertFalse(any(a[0] == 'taskkill' for a in fake.calls))

    def test_ready_instance_is_not_restarted(self):
        fake = FakeMuMu(); fake.hung = False
        self.launcher(fake).prepare_android(self.account, lambda: True, lambda p, d: None, NOWAIT)
        self.assertFalse(any('control' in a for a in fake.calls))


class Store:
    def __init__(self):
        self.flags = {}

    def flag(self, account, name, *value):
        return self.flags.get(name)

    def unresolved(self, account):
        return []


class Recovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.started = []
        self.ready = False

    def watch(self, *workers):
        launcher = SimpleNamespace(adb_ready=lambda account: self.ready)
        m = SimpleNamespace(cfg={'data_dir': self.tmp}, emergency=threading.Event(), workers=list(workers),
                            daily_startup=SimpleNamespace(launcher=launcher, busy=set()), store=None, notifier=None)
        watch = sr.Watch(m)
        watch._vm_restart_job = lambda w, why: (self.started.append((w.id, why)), watch.busy.discard(w.id))
        return watch

    def worker(self, account, minutes, now, reason='adb_disconnected'):
        w = SimpleNamespace(id=account, name=account, history=[(now - minutes * 60, '정지: ' + reason)],
                            paused=threading.Event(), stop=threading.Event(), reason=reason, store=Store(),
                            operation=None, boot_preparing=False, last_seen=None, last_image=None, world_cycle=None,
                            account={'id': account})
        w.paused.set()
        return w

    def test_every_account_restarts_its_instance_after_three_minutes(self):
        now = 1_800_000_000
        for account in ('account1', 'account2', 'account3'):
            w = self.worker(account, 4, now)
            watch = self.watch(w)
            self.assertEqual(watch.check(w, now), 'vm_restart', account)
        self.assertEqual([s[0] for s in self.started], ['account1', 'account2', 'account3'])

    def test_short_pause_adb_back_manual_pause_and_budget_hold(self):
        now = 1_800_000_000
        w = self.worker('account1', 2, now)
        self.assertIsNone(self.watch(w).check(w, now))                     # under 3 minutes
        w = self.worker('account1', 5, now); self.ready = True
        self.assertIsNone(self.watch(w).check(w, now))                     # ADB answers again
        self.ready = False
        w = self.worker('account1', 5, now); w.store.flags['manual_pause'] = 'user_pause'
        self.assertIsNone(self.watch(w).check(w, now))                     # user pause
        w = self.worker('account1', 5, now); watch = self.watch(w)
        self.assertEqual(watch.check(w, now), 'vm_restart')
        self.assertIsNone(watch.check(w, now + 60))                        # 15 min gap
        self.assertEqual(watch.check(w, now + sr.VM_GAP_SECONDS + 1), 'vm_restart')

    def test_other_pause_reasons_do_not_restart_the_instance(self):
        now = 1_800_000_000
        w = self.worker('account2', 30, now, reason='rune_inventory_full')
        self.assertIsNone(self.watch(w).check(w, now))
        self.assertEqual(self.started, [])


if __name__ == '__main__':
    unittest.main()
