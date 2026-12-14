"""2026-11-22 user: "겜키다가 업데이트 요청화면나오면 업데이트 누르도록". Forced update (real 11-18
screens): game popup [확인] -> Google Play [업데이트] -> [플레이]; 'Remove' is never pressed."""
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from swmanager import startup
from swmanager.startup import StartupVision, handle, preflight, open_store
from swmanager.vision import Observation

FIX = Path(__file__).parent / 'fixtures' / 'update-20261118'
img = lambda n: Image.open(FIX / n).convert('RGB')


class Device:
    def __init__(self, image): self.image = image; self.taps = []
    def capture(self): return self.image
    def tap(self, xy): self.taps.append(xy)


def worker(image, state='unknown'):
    e = [threading.Event() for _ in range(3)]
    store = SimpleNamespace(flag=lambda *a: None, unresolved=lambda a: [])
    w = SimpleNamespace(id='account2', cfg={'mode': 'live', 'stable_frames': 2, 'adb_executable': 'adb.exe'},
                        account={'serial': '127.0.0.1:16416'}, paused=e[0], emergency=e[1], stop=e[2], store=store,
                        operation=None, remote_ticket=None, expected=None, streak=5, history=[], device=Device(image),
                        rec=SimpleNamespace(startup=StartupVision('profiles'),
                                            recognize=lambda im: SimpleNamespace(state=state)))
    w.pause = lambda r: setattr(w, 'paused_reason', r)
    return w


class Recognition(unittest.TestCase):
    def test_three_update_screens_and_normal_game(self):
        v = StartupVision('profiles')
        self.assertEqual(v.facts(img('game-update-popup.png'))['startup_action'], 'startup_update_confirm')
        self.assertEqual(v.facts(img('store-update.png'))['startup_action'], 'startup_store_update')
        self.assertEqual(v.facts(img('store-play.png'))['startup_action'], 'startup_store_play')
        self.assertEqual(v.facts(img('game-live.png')), {})

    def test_extra_data_dialog_any_size(self):
        # 10:57 account2 stopped at '총 0.02MB의 데이터가 다운로드 됩니다' (4-line layout; the old
        # anchors held '14.40MB' and an older 3-line layout). Accept is '예' on the left.
        v = StartupVision('profiles')
        for name in ('data-download-0.02mb-20261122.png', 'data-download-14.40mb.png'):
            f = v.facts(img(name))
            self.assertEqual((f.get('state'), f.get('startup_action')), ('startup_download', 'startup_download_accept'), name)
            self.assertLess(f['startup_xy'][0], 480)            # '아니오' is at x ~587

    def test_button_is_the_left_blue_one_never_remove(self):
        v = StartupVision('profiles')
        for name in ('store-update.png', 'store-play.png'):
            x, y = v.facts(img(name))['startup_xy']
            self.assertLess(x, 320)            # 'Remove' sits at x ~434 (1000x562)


class Handling(unittest.TestCase):
    def test_store_update_is_tapped_on_the_button(self):
        w = worker(img('store-update.png'))
        f = dict(w.rec.startup.facts(w.device.image)); state = f.pop('state')
        self.assertTrue(handle(w, Observation(state, f, {}), 100.0, stable=2))
        self.assertEqual(w.device.taps, [(round(222 * 1920 / 1000), round(255 * 1080 / 562))])

    def test_popup_ok_then_store_opened_once_when_the_game_closed(self):
        w = worker(img('game-update-popup.png'))
        f = dict(w.rec.startup.facts(w.device.image)); state = f.pop('state')
        handle(w, Observation(state, f, {}), 100.0, stable=2)
        self.assertEqual(w.update_confirmed_at, 100.0)
        w.device.image = Image.new('RGB', (1920, 1080))          # Android home / black: no startup facts
        with patch.object(startup, 'open_store', return_value='com.com2us.smon.normal.freefull.google.kr.android.common') as op:
            self.assertTrue(preflight(w, w.device.image, 105.0))   # waits inside the delay
            op.assert_not_called()
            self.assertTrue(preflight(w, w.device.image, 111.0))
            self.assertTrue(preflight(w, w.device.image, 120.0) in (True, False))
        op.assert_called_once_with('adb.exe', '127.0.0.1:16416')

    def test_no_store_when_the_game_went_on(self):
        w = worker(img('game-live.png'), state='dungeon_home')
        w.update_confirmed_at = 100.0; w.update_store_opened = False
        with patch.object(startup, 'open_store') as op:
            # 2026-12-14: a village frame inside 30 s of OK only waits (17:02 다에: the game had not closed yet).
            self.assertTrue(preflight(w, w.device.image, 120.0))
            self.assertEqual(w.update_confirmed_at, 100.0)
            self.assertFalse(preflight(w, w.device.image, 135.0))
        op.assert_not_called()
        self.assertIsNone(w.update_confirmed_at)


class OpenStore(unittest.TestCase):
    def run_with(self, packages):
        calls = []
        def run(args, **kw):
            calls.append(args)
            return SimpleNamespace(stdout=packages.encode() if 'pm' in args else b'')
        return calls, run

    def test_official_store_page_of_the_single_game_package(self):
        calls, run = self.run_with('package:com.com2us.smon.normal.freefull.google.kr.android.common\n')
        self.assertEqual(open_store('adb', 's', run), 'com.com2us.smon.normal.freefull.google.kr.android.common')
        self.assertIn('market://details?id=com.com2us.smon.normal.freefull.google.kr.android.common', calls[1])
        self.assertIn('com.android.vending', calls[1])

    def test_ambiguous_or_foreign_package_is_refused(self):
        for listing in ('', 'package:com.com2us.smon.a\npackage:com.com2us.smon.b\n', 'package:evil;rm\n'):
            calls, run = self.run_with(listing)
            with self.assertRaises(ValueError):
                open_store('adb', 's', run)
            self.assertEqual(len(calls), 1)


class LoginHelper(unittest.TestCase):
    def test_login_only_route_accepts_the_update_actions(self):
        from swmanager.startup_login import LOGIN_ACTIONS, CLOSE_ACTIONS
        for a in ('startup_update_confirm', 'startup_store_update', 'startup_store_play'):
            self.assertIn(a, LOGIN_ACTIONS)
            self.assertNotIn(a, CLOSE_ACTIONS)       # bounded to 3 attempts like 'start'


if __name__ == '__main__':
    unittest.main()
