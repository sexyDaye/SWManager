"""2026-11-24 user item 5: per-account / all-accounts state reset. In-progress state (World
Arena pending match, Challenge ownership, arena request, remote ticket, pause) is cleared;
an unconfirmed trade is never erased."""
import unittest
from unittest.mock import Mock

import test_safety as fixture
from swmanager.state_reset import reset_worker


class StateReset(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w

    def test_in_progress_state_is_cleared_and_management_resumes(self):
        w = self.w
        w.challenge.task = {'enabled': True, 'mode': 'swc', 'phase': 'in_match'}
        w.store.flag(w.id, 'manual_pause', 'challenge_owned')
        w.pause('unknown_screen_persisted')           # (pause itself fails older requests)
        w.arena_cycle.set_phase('drain'); cb = Mock(); w.arena_cycle.request = {'id': 'a', 'callback': cb}
        t = Mock(); w.remote_ticket = {'id': 'r', 'action': 'dungeon:dragon', 'callback': t}
        w.dimension_arena.task = {'enabled': True, 'phase': 'fight'}
        text = reset_worker(w)
        self.assertIn('상태 리셋 완료', text)
        self.assertFalse(w.challenge.task['enabled'])
        self.assertFalse(w.store.flag(w.id, 'manual_pause'))
        self.assertEqual(w.arena_cycle.phase, ''); self.assertIsNone(w.arena_cycle.request)
        self.assertEqual(cb.call_args[0][1], 'cancelled'); self.assertEqual(t.call_args[0][1], 'cancelled')
        self.assertIsNone(w.remote_ticket)
        self.assertFalse(w.dimension_arena.task['enabled'])
        self.assertFalse(w.paused.is_set())

    def test_unresolved_trade_is_kept_and_account_stays_paused(self):
        w = self.w
        oid = w.store.begin(w.id, 'sale', 'x')
        text = reset_worker(w)
        self.assertIn('보존', text)
        self.assertTrue(w.store.unresolved(w.id))
        self.assertTrue(w.paused.is_set())

    def test_kakao_command_parses(self):
        import re
        pat = r'(?:([123])\s*번(?:\s*계정)?|전체)\s*상태\s*리셋'
        self.assertEqual(re.fullmatch(pat, '2번 상태 리셋')[1], '2')
        self.assertIsNone(re.fullmatch(pat, '전체 상태 리셋')[1])
        self.assertIsNone(re.fullmatch(pat, '2번 상태'))


if __name__ == '__main__':
    unittest.main()


class ResetReturnsHome(unittest.TestCase):
    """2026-11-24 user: "상태리셋을 할때 메인화면으로 회귀하도록". Mode screens the normal
    recognizer cannot read are left by the reset itself; the village ends the return."""
    @classmethod
    def setUpClass(cls):
        from pathlib import Path
        from swmanager.vision import Recognizer
        cls.root = Path(__file__).resolve().parents[1]
        cls.rec = Recognizer(cls.root / 'profiles/account3.json')

    def worker(self, image):
        import threading, time as _t
        from types import SimpleNamespace
        from PIL import Image
        taps = []
        e = [threading.Event() for _ in range(3)]
        w = SimpleNamespace(id='account3', rec=self.rec, paused=e[0], emergency=e[1], stop=e[2], history=[],
                            device=SimpleNamespace(capture=lambda: image, tap=taps.append),
                            reset_home={'until': _t.monotonic() + 60, 'last': -1e9, 'home': 0})
        return w, taps

    def img(self, rel):
        from PIL import Image
        return Image.open(self.root / rel).convert('RGB')

    def test_world_arena_lobby_is_left_with_back(self):
        from swmanager.state_reset import home_tick
        im = self.img('tests/fixtures/reset-home-20261124/world-arena-lobby.png')
        w, taps = self.worker(im)
        self.assertTrue(home_tick(w, im, 100.0))
        self.assertEqual(taps, [[round(950 * im.width / 1000), round(514 * im.height / 562)]])

    def test_swc_lobby_and_result_are_closed(self):
        from swmanager.state_reset import home_tick
        for rel, label in (('evidence/swc-20261120/swc-lobby-20of20-account2.png', 'reset_leave_swc'),
                           ('evidence/swc-20261120/result-defeat-account2.png', 'reset_close_swc_result')):
            im = self.img(rel)
            w, taps = self.worker(im)
            self.assertTrue(home_tick(w, im, 100.0), rel)
            self.assertEqual(len(taps), 1, rel)
            self.assertEqual(w.history[-1][1], label)

    def test_village_ends_the_return_without_input(self):
        from swmanager.state_reset import home_tick
        im = self.img('tests/fixtures/mailbox-20261121/home-repeat-menu.png')
        w, taps = self.worker(im)
        self.assertFalse(home_tick(w, im, 100.0)); self.assertFalse(home_tick(w, im, 101.0))
        self.assertIsNone(w.reset_home); self.assertEqual(taps, [])

    def test_battle_screen_is_not_tapped(self):
        from swmanager.state_reset import home_tick
        im = self.img('tests/fixtures/panel-20261121/maris-turn-start.png')
        w, taps = self.worker(im)
        self.assertFalse(home_tick(w, im, 100.0)); self.assertEqual(taps, [])
