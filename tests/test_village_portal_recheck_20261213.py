"""2026-12-13 14:08/14:31/15:02 칸다소바 (user "칸다소바는 왜 또 멈췄니"): after every relogin the game-start order's
death30 step tapped the village portal, but the pre-tap recheck refused it for 5 min ('facility fresh
rejected=point_missing'; 12-10 392x, 12-11 226x) -> remote_command_timeout. The village read found the
portal by its body templates; the recheck only used the arena marker locator. Also 15:06 kakao '전체 차원아레나
시작' left that order's dungeon ticket pending, and it expired during the fights."""
import unittest
import time
from pathlib import Path
from unittest.mock import Mock, patch
from PIL import Image, ImageDraw
from swmanager.vision import Recognizer, Observation
from swmanager import morning_routine
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
VILLAGE = ROOT / 'tests/data/hunik-village-20261213/village-1000.png'
PROFILES = ('account1', 'account2', 'account3')


class PortalRecheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = Image.open(VILLAGE).convert('RGB')
        cls.recs = {a: Recognizer(ROOT / f'profiles/{a}.json') for a in PROFILES}

    def worker(self, account, image):
        f = fixture.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        w = f.w; w.rec = self.recs[account]; f.adb.capture = lambda: image
        w.remote_ticket = {'id': 'morning-x-death', 'action': 'dungeon:death', 'phase': 'requested',
                           'expires': 999999999, 'callback': lambda *args: None}
        return f, w

    def test_marker_locator_alone_misses_this_portal(self):
        for a in PROFILES:
            o = self.recs[a].recognize(self.raw)
            self.assertEqual((o.state, o.facts.get('menu')), ('dungeon_home', 'basic'), a)
            self.assertEqual(o.facts.get('facility_button'), [389, 372], a)
            self.assertFalse(o.facts.get('idle_facility_verified'), a)

    def test_portal_tap_is_accepted_for_every_account(self):
        for a in PROFILES:
            f, w = self.worker(a, self.raw)
            o = self.recs[a].recognize(self.raw)
            with patch.object(self.recs[a], 'recognize', side_effect=[o, o]):
                w.tick(20); w.tick(20.1)
            self.assertEqual(w.last_action, 'select_battle_facility', a)
            self.assertEqual(len(f.adb.taps), 1, a)

    def test_portal_gone_on_the_fresh_frame_is_never_tapped(self):
        changed = self.raw.copy()
        ImageDraw.Draw(changed).rectangle((300, 280, 470, 430), fill='black')
        for a in PROFILES:
            f, w = self.worker(a, self.raw)
            calls = [0]
            def capture():
                calls[0] += 1
                return self.raw if calls[0] <= 2 else changed
            f.adb.capture = capture
            o = self.recs[a].recognize(self.raw)
            with patch.object(self.recs[a], 'recognize', side_effect=[o, o]):
                w.tick(20); w.tick(20.1)
            self.assertFalse(f.adb.taps, a)


class DarenaOverGameStart(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def test_request_cancels_the_game_start_dungeon_ticket(self):
        for a in PROFILES:
            w, adb, rec = self.f.worker(a); old = Mock()
            w.remote_ticket = {'id': 'morning-2026-12-13-' + a + '-death', 'action': 'dungeon:death',
                               'phase': 'requested', 'expires': 1e12, 'callback': old}
            w.dimension_arena.request('batch-' + a, Mock())
            self.assertIsNone(w.remote_ticket, a)
            self.assertEqual(old.call_args.args[1], 'cancelled', a)
            self.assertFalse(adb.taps, a)

    def test_user_dungeon_ticket_is_kept(self):
        for a in PROFILES:
            w, adb, rec = self.f.worker(a); old = Mock()
            w.remote_ticket = {'id': 'kakao-123', 'action': 'dungeon:death', 'phase': 'requested',
                               'expires': 1e12, 'callback': old}
            w.dimension_arena.request('batch-' + a, Mock())
            self.assertEqual(w.remote_ticket['id'], 'kakao-123', a)
            self.assertFalse(old.called, a)

    def test_game_start_order_waits_while_the_request_runs(self):
        for a in PROFILES:
            w, adb, rec = self.f.worker(a)
            morning_routine.arm(w, '2026-12-13', 'run-' + a)
            t = morning_routine.task(w); t['phase'] = 'dungeon'; morning_routine.save(w, t)
            w.dimension_arena.request('batch-' + a, Mock())
            w.streak = 2
            o = Observation('dungeon_home', {'menu': 'basic', 'facility_button': [389, 372], 'energy': 400}, {})
            with patch.object(w, 'start_remote') as start:
                self.assertFalse(morning_routine.tick(w, o, 10))
            self.assertFalse(start.called, a)
            self.assertEqual(morning_routine.task(w)['phase'], 'dungeon', a)


if __name__ == '__main__':
    unittest.main()
