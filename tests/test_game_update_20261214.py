"""2026-12-14 17:02~17:05 forced update on all three windows (real frames):
- 다에: the village showed ~2 s after the in-game notice's OK, which cleared the update; the Chrome/HIVE page that
  followed paused the account, and the relaunched game showed a second wording on the title screen.
- 칸다소바: Google Play showed a 'Google Play Pass 사용해 보기' offer after the update. Only '나중에' is pressed."""
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from swmanager import startup
from swmanager.startup import StartupVision, handle, preflight
from swmanager.startup_login import LOGIN_ACTIONS, CLOSE_ACTIONS
from swmanager.vision import Observation
from test_game_update_20261122 import worker

DATA = Path(__file__).parent / 'data' / 'update-20261214'
img = lambda n: Image.open(DATA / n).convert('RGB')


class Screens(unittest.TestCase):
    def test_real_frames(self):
        v = StartupVision('profiles')
        self.assertEqual(v.facts(img('update-title-dae.png')),
                         {'state': 'startup_update_required', 'startup_action': 'startup_update_confirm', 'startup_xy': [500, 369]})
        self.assertEqual(v.facts(img('store-playpass-kandasoba.png')),
                         {'state': 'startup_store_promo', 'startup_action': 'startup_store_promo_later', 'startup_xy': [429, 446]})
        self.assertEqual(v.facts(img('chrome-hive-okjeol.png')), {})

    def test_old_update_screens_unchanged(self):
        v = StartupVision('profiles')
        old = Path(__file__).parent / 'fixtures' / 'update-20261118'
        for p in sorted(old.glob('*.png')):
            self.assertNotEqual(v.facts(Image.open(p).convert('RGB')).get('state'), 'startup_store_promo', p.name)

    def test_play_pass_later_is_tapped_never_the_offer(self):
        w = worker(img('store-playpass-kandasoba.png'))
        f = dict(w.rec.startup.facts(w.device.image)); state = f.pop('state')
        self.assertTrue(handle(w, Observation(state, f, {}), 100.0, stable=2))
        x, y = w.device.taps[-1]
        self.assertTrue(abs(x - 429 * 1920 / 1000) < 3 and abs(y - 446 * 1080 / 562) < 3, w.device.taps)
        self.assertLess(x, 870)          # '확인해 보기' (subscription) spans x 460~592 of 1000 = 883~1137 px

    def test_login_helper_accepts_the_later_action(self):
        self.assertIn('startup_store_promo_later', LOGIN_ACTIONS)
        self.assertIn('startup_store_promo_later', CLOSE_ACTIONS)


class NpcDialog(unittest.TestCase):
    """17:13 after the update: 아이린's '미니 게임 광장' line on all three villages (real frames)."""
    def test_three_accounts(self):
        v = StartupVision('profiles')
        npc = Path(__file__).parent / 'data' / 'npc-dialog-20261214'
        for name in ('irene-dae.png', 'irene-okjeol.png', 'irene-kandasoba.png'):
            self.assertEqual(v.facts(Image.open(npc / name).convert('RGB')),
                             {'state': 'startup_npc_dialog', 'startup_action': 'startup_npc_next', 'startup_xy': [500, 505]}, name)
        self.assertIn('startup_npc_next', LOGIN_ACTIONS)


class Settle(unittest.TestCase):
    def test_village_frame_right_after_ok_does_not_cancel_the_store(self):
        w = worker(img('update-title-dae.png'))
        f = dict(w.rec.startup.facts(w.device.image)); state = f.pop('state')
        handle(w, Observation(state, f, {}), 100.0, stable=2)
        self.assertEqual(w.update_confirmed_at, 100.0)
        w.rec.recognize = lambda im: type('O', (), {'state': 'dungeon_home'})()
        w.device.image = Image.new('RGB', (1920, 1080), (40, 90, 40))
        with patch.object(startup, 'open_store', return_value='com.com2us.smon.x') as op:
            self.assertTrue(preflight(w, w.device.image, 102.0))     # 17:02:17 village frame: wait, keep the update
            self.assertEqual(w.update_confirmed_at, 100.0)
            w.rec.recognize = lambda im: type('O', (), {'state': 'unknown'})()
            self.assertTrue(preflight(w, img('chrome-hive-okjeol.png'), 111.0))   # Chrome page: store opened
        op.assert_called_once()


if __name__ == '__main__':
    unittest.main()
