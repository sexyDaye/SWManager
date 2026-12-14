"""User policy (2026-11-09): crystal-reward rivals first, Amir (honor only) when none is ready."""
import unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
from swmanager.vision import Recognizer, Observation
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'evidence/rival-crystal-20261109'


class RivalRowReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec = Recognizer(ROOT / 'profiles/account2.json')

    def read(self, name):
        im = Image.open(FIX / name).convert('RGB')
        return self.rec.recognize(im), self.rec.arena.rival_buttons(im.resize((1000, 562), Image.Resampling.LANCZOS))

    def test_top_of_list_picks_first_ready_crystal_rival_not_amir(self):
        o, f = self.read('rivals-top.png')
        self.assertEqual(o.state, 'arena_rivals')
        rows = [(r['ready'], r['crystal']) for r in f['rival_rows']]
        self.assertEqual(rows, [(True, False), (True, True), (True, True), (True, True), (False, True)])
        self.assertEqual(f['arena_xy'][1], f['rival_rows'][1]['xy'][1])   # 그리디, not 아미르
        self.assertEqual(o.facts['arena_xy'], f['arena_xy'])
        self.assertTrue(f['rival_crystal_ready'])

    def test_scrolled_list_reads_cooldowns_and_ready_crystal_rivals(self):
        _, f = self.read('rivals-bottom.png')
        rows = [(r['ready'], r['crystal']) for r in f['rival_rows']]
        # 2026-11-09 22:46: the half-hidden top row (Morgana, '전투' fully visible)
        # is recovered by the evenly-spaced gap re-read.
        self.assertEqual(rows, [(True, True), (True, True), (False, True), (False, True), (True, True)])
        self.assertFalse(f['rival_plain_ready'])                             # Amir scrolled away


class RivalGapRereadTests(unittest.TestCase):
    """2026-11-09 22:46 account1: each settled frame lacked one row; after scrolling down
    the missing one was the ready +2 crystal 사이, so five wings went to Amir."""

    def test_missing_middle_row_is_reread(self):
        rec = Recognizer(ROOT / 'profiles/account2.json')
        im = Image.open(FIX / 'rivals-morgana-clipped.png').convert('RGB').resize((1000, 562), Image.LANCZOS)
        rows = rec.arena.rival_rows(im)
        self.assertEqual([r['ready'] for r in rows], [True, False, False, False, False])   # 캘런 was missed
        self.assertEqual([r['xy'][1] for r in rows], [134, 205, 286, 367, 447])

    def test_account1_list_reads_amir_and_every_cooldown_row(self):
        rec = Recognizer(ROOT / 'profiles/account1.json')
        im = Image.open(ROOT / 'evidence/rival-skip-20261109/account1-rivals-top.png').convert('RGB')
        f = rec.arena.rival_buttons(im.resize((1000, 562), Image.LANCZOS))
        self.assertEqual([(r['ready'], r['crystal']) for r in f['rival_rows']],
                         [(True, False), (False, True), (False, True), (False, True)])
        self.assertTrue(f['rival_plain_ready'])
        self.assertFalse(f['rival_crystal_ready'])       # 사이 is below the fold here: scroll down

    def test_gap_reread_adds_nothing_to_a_complete_list(self):
        rec = Recognizer(ROOT / 'profiles/account2.json')
        im = Image.open(FIX / 'rivals-top.png').convert('RGB').resize((1000, 562), Image.LANCZOS)
        self.assertFalse(any(r.get('inferred') for r in rec.arena.rival_rows(im)))


class ClippedTopRowTests(unittest.TestCase):
    def test_partly_hidden_top_row_morgana_is_read_as_ready_crystal(self):
        # User screenshot 2026-11-09 (list scrolled to the bottom, Morgana clipped at the top).
        rec = Recognizer(ROOT / 'profiles/account2.json')
        im = Image.open(FIX / 'rivals-morgana-clipped.png').convert('RGB').resize((1000, 562), Image.LANCZOS)
        f = rec.arena.rival_buttons(im)
        self.assertTrue(f['rival_rows'][0]['ready'] and f['rival_rows'][0]['crystal'])
        self.assertTrue(f['rival_crystal_ready'])
        self.assertEqual(f['arena_xy'][1], f['rival_rows'][0]['xy'][1])


class RivalScrollTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True
        self.w.cfg['arena_rival_search'] = True   # the old scrolling search (off by default since 2026-12-15)
        self.w.device.drag = Mock(return_value=True)
        self.a.set_phase('drain')

    def rivals(self, rows, now, settled=True):
        crystal = [r for r in rows if r['ready'] and r['crystal']]
        plain = [r for r in rows if r['ready'] and not r['crystal']]
        choice = (crystal or plain or [None])[0]
        facts = {'arena_layout': 'arena_rivals', 'wings': 6, 'rival_rows': rows, 'rival_ready': True if choice else None,
                 'rival_crystal_ready': bool(crystal), 'rival_plain_ready': bool(plain),
                 'arena_action': 'arena_challenge' if choice else None, 'arena_xy': choice['xy'] if choice else None}
        o = Observation('arena_rivals', facts, {})
        self.w.rec.observation = o; self.w.streak = 2
        if settled:
            # The list must be read the same way twice, after any scroll has settled.
            self.a.rival_scrolled_at = -1e9
            self.a.tick(o, now)
        return self.a.tick(o, now)

    def test_mid_scroll_frame_does_not_send_bot_back_to_amir(self):
        # 2026-11-09 18:51 account2: after scrolling down, one settling frame missed
        # Morgana (ready, crystal) and the bot scrolled back up and fought Amir.
        import time
        self.a.rival_scan = {'down': True}
        self.a.rival_scrolled_at = time.monotonic()            # just scrolled
        moving = [self.row(286, False, True), self.row(367, False, True), self.row(448, False, True)]
        settled = [self.row(134, True, True), self.row(205, False, True), self.row(286, False, True), self.row(447, False, True)]
        self.rivals(moving, 100, settled=False)
        self.assertNotEqual(self.w.last_action, 'scroll_rivals_up')
        self.w.device.drag.assert_not_called()
        self.a.rival_scrolled_at = -1e9                         # list stopped
        self.rivals(settled, 102)
        self.assertEqual(self.w.last_action, 'arena_challenge')
        self.assertEqual(self.w.device.drag.call_count, 0)

    def test_flickering_reading_is_not_held_forever(self):
        import time
        a, b = [self.row(134, True, True)], [self.row(134, True, True), self.row(205, False, True)]
        self.a.rival_scrolled_at = time.monotonic() - 3          # settled, but readings alternate
        for i, rows in enumerate((a, b, a)):
            self.rivals(rows, 100 + 2 * i, settled=False)
        self.assertNotEqual(self.w.last_action, 'arena_challenge')
        self.a.rival_scrolled_at = time.monotonic() - 10         # still alternating after the limit
        self.rivals(b, 110, settled=False)
        self.assertEqual(self.w.last_action, 'arena_challenge')

    def row(self, y, ready, crystal):
        return {'xy': [810, y], 'ready': ready, 'crystal': crystal}

    def test_ready_crystal_rival_is_challenged_without_scrolling(self):
        self.rivals([self.row(163, True, False), self.row(243, True, True)], 100)
        self.assertEqual(self.w.last_action, 'arena_challenge')
        self.w.device.drag.assert_not_called()

    def test_only_amir_visible_steps_down_twice_then_back_up_then_amir(self):
        top = [self.row(163, True, False), self.row(243, False, True), self.row(324, False, True)]
        middle = [self.row(152, False, True), self.row(233, False, True), self.row(314, False, True)]
        bottom = [self.row(215, False, True), self.row(286, False, True)]
        self.rivals(top, 100)
        self.assertEqual(self.w.last_action, 'scroll_rivals_down')
        self.a.recent_exit_taps = {}
        self.rivals(middle, 102)
        self.assertEqual(self.w.last_action, 'scroll_rivals_down')
        self.a.recent_exit_taps = {}
        self.rivals(bottom, 104)
        self.assertEqual(self.w.last_action, 'scroll_rivals_up')
        self.a.recent_exit_taps = {}
        self.rivals(top, 106)
        self.assertEqual(self.w.last_action, 'arena_challenge')   # Amir
        self.assertEqual(self.w.device.drag.call_count, 3)

    def test_down_steps_are_slow_three_row_swipes_not_flings(self):
        # 2026-11-10 account2: a fast fling overshot Morgana (6th row) every time.
        from swmanager import arena as arena_module
        self.rivals([self.row(163, True, False), self.row(243, False, True)], 100)
        (start, end), kwargs = self.w.device.drag.call_args
        self.assertEqual(kwargs, {'duration_ms': arena_module.RIVAL_STEP_SWIPE_MS})
        self.assertGreaterEqual(arena_module.RIVAL_STEP_SWIPE_MS, 600)
        height = start[1] / 450 * 562
        self.assertAlmostEqual((start[1] - end[1]) / height * 562, 243, delta=2)   # 3 rows of 81

    def test_morgana_in_the_middle_step_is_challenged(self):
        top = [self.row(163, True, False), self.row(243, False, True), self.row(324, False, True)]
        middle = [self.row(152, False, True), self.row(233, False, True), self.row(324, True, True)]
        self.rivals(top, 100)
        self.a.recent_exit_taps = {}
        self.rivals(middle, 102)
        self.assertEqual(self.w.last_action, 'arena_challenge')
        self.assertEqual(self.w.device.drag.call_count, 1)


if __name__ == '__main__':
    unittest.main()
