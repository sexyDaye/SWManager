"""2026-11-11 account2: a finished exploration is shown by a glowing gate icon on
the left edge (village, arena, World Arena); the bot never saw it."""
import unittest
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'evidence/exploration-notice-20261111'


def normalized(path):
    return Image.open(path).convert('RGB').resize((1000, 562), Image.Resampling.LANCZOS)


class ExplorationNoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.vision import Recognizer
        cls.vision = Recognizer(ROOT / 'profiles/account2.json').arena

    def test_notice_found_on_dimmed_arena_screen(self):
        point = self.vision.exploration_notice(normalized(EVIDENCE / 'account1_arena_with_notice.png'))
        self.assertIsNotNone(point)
        self.assertLessEqual(max(abs(a - b) for a, b in zip(point, (36, 165))), 3)

    def test_no_notice_without_icon(self):
        for name in ('account3_arena_without_notice.png', 'account2_repeat_window.png'):
            self.assertIsNone(self.vision.exploration_notice(normalized(EVIDENCE / name)), name)

    def test_notice_marks_exploration_complete_on_home(self):
        facts = self.vision.home_completion(normalized(EVIDENCE / 'account1_arena_with_notice.png'), basic=True)
        self.assertTrue(facts.get('exploration_complete'))
        self.assertTrue(facts.get('exploration_notice'))
        self.assertNotIn('facility_button', facts if not facts.get('dungeon_complete') else {})

    def test_fresh_tap_check_accepts_the_notice(self):
        im = normalized(EVIDENCE / 'account1_arena_with_notice.png')
        point = self.vision.exploration_notice(im)
        self.assertEqual(self.vision.locate_complete(im, near=point, kind='exploration'), point)


if __name__ == '__main__':
    unittest.main()


import test_safety as fixture
from swmanager.vision import Observation


class DimensionWindowPeekTests(unittest.TestCase):
    def setUp(self):
        from swmanager.dimension import DimensionCycle
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.c = DimensionCycle(self.w); self.c.start('all')
        self.key = self.c.task['regions'][self.c.task['index']]

    def running(self):
        return Observation('dimension_running', {'region': self.key, 'stage': 5, 'count': 3}, {})

    def test_peek_waits_ten_minutes_after_the_last_one(self):
        import time
        self.c.task['peek_at'] = time.time() + 600
        self.assertIsNone(self.c.decide(self.running()))

    def test_due_peek_hides_window_without_touching_the_batch(self):
        self.c.task['peek_at'] = 1
        self.assertEqual(self.c.decide(self.running()), ('dimension_peek_home', [934, 79]))
        self.assertEqual(self.c.task['phase'], 'running')
        self.assertTrue(self.c.task['inflight'])


if __name__ == '__main__':
    unittest.main()


class ShortExplorationResultTests(unittest.TestCase):
    """18:51 account1: a run that ended at 07:54:03 (not 08:00:00) was unknown."""
    def test_chest_result_is_recognized(self):
        from swmanager.vision import Recognizer
        rec = Recognizer(ROOT / 'profiles/account1.json')
        rec.exploration.enabled = True
        raw = Image.open(EVIDENCE / 'account1_exploration_result_chest.png').convert('RGB')
        f = rec.exploration.facts(raw, raw.resize((1000, 562), Image.Resampling.LANCZOS))
        self.assertEqual(f.get('state'), 'exploration_result_closed')
        self.assertEqual(f.get('xy'), [335, 303])


class SameTapRepeatTests(unittest.TestCase):
    """18:55: the same button was sent twice while the old screen still showed."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle

    def tap(self, name, xy, now):
        o = Observation('arena_match', {'match_rows': [{'xy': xy}]}, {})
        self.w.rec.observation = o; self.w.streak = 2
        return self.a.tap(o, name, xy, now)

    def test_same_button_is_not_resent_within_three_seconds(self):
        self.assertTrue(self.tap('arena_match_view', [810, 215], 100))
        self.assertFalse(self.tap('arena_match_view', [810, 215], 102))
        self.assertEqual(len(self.f.adb.taps), 1)

    def test_other_button_is_allowed(self):
        self.assertTrue(self.tap('arena_match_view', [810, 215], 100))
        self.assertTrue(self.tap('arena_match_view', [810, 296], 102))


class ShortExplorationOpenTests(unittest.TestCase):
    """18:58 account1: the claimed result (07:54:03) was read as unclaimed and
    claimed again until the transition guard paused it."""
    def facts(self, name):
        from swmanager.vision import Recognizer
        rec = Recognizer(ROOT / 'profiles/account1.json')
        rec.exploration.enabled = True
        raw = Image.open(EVIDENCE / name).convert('RGB')
        return rec.exploration.facts(raw, raw.resize((1000, 562), Image.Resampling.LANCZOS))

    def test_claimed_short_run_is_result_open_and_restarts_eight_hours(self):
        f = self.facts('account1_exploration_result_open.png')
        self.assertEqual(f.get('state'), 'exploration_result_open')
        self.assertEqual((f.get('raid'), f.get('difficulty'), f.get('hours')), ('chaos', 5, 8))

    def test_unclaimed_stays_closed(self):
        self.assertEqual(self.facts('account1_exploration_result_chest.png').get('state'), 'exploration_result_closed')
