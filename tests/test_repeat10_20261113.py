"""2026-11-13 08:54-08:58: all three accounts stopped.
- accounts 2/3: the game cleared the '30회 연속 전투' box (button 'x10'); the dungeon
  restart and the Inferas preparation were refused.
- account1: the exploration sale grid showed again for ~1 s before the
  '영웅 등급 이상의 보석/연마석' warning appeared; the account paused at once."""
import time
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Observation
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / 'qa-native/repeat10-20261113'


class DungeonRepeatTen(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.w.remote_ticket = None

    def test_restart_accepts_the_x10_preparation(self):
        w = self.w
        w.expected = {'finished_no_sale'}; w.deadline = 100
        w.rec.observation = Observation('sold', {'energy': '400', 'dungeon': 'dragon'}, {})
        w.tick(0); w.tick(.1)
        self.assertEqual(w.last_action, 'restart')
        self.assertIn('dungeon_restart', w.expected)

    def test_x10_box_is_checked_then_started(self):
        o = Observation('dungeon_restart', {'dungeon': 'dragon', 'difficulty': 'hard', 'repeat': '10'}, {})
        self.assertEqual(self.w.plan(o)[0], 'set_repeat_30')
        o = Observation('dungeon_restart', {'dungeon': 'dragon', 'difficulty': 'hard', 'repeat': '30'}, {})
        self.assertEqual(self.w.plan(o)[0], 'start')

    def test_the_box_is_tapped_once_then_waits_for_the_screen(self):
        o = Observation('dungeon_restart', {'dungeon': 'death', 'difficulty': 'hard', 'repeat': '10'}, {})
        self.assertEqual(self.w.plan(o)[0], 'set_repeat_30')
        self.assertIsNone(self.w.plan(o))                  # 09:10 account2 toggled it 5 times
        self.w._repeat_box_at -= 3.1
        self.assertEqual(self.w.plan(o)[0], 'set_repeat_30')

    def test_unverified_target_is_still_refused(self):
        with self.assertRaises(ValueError):
            self.w.plan(Observation('dungeon_restart', {'dungeon': None, 'difficulty': 'hard', 'repeat': '10'}, {}))

    def test_real_dragon_x10_frame(self):
        path = DIR / 'account2-dragon-x10.png'
        if not path.exists(): self.skipTest('frame required')
        from swmanager.vision import Recognizer
        o = Recognizer(ROOT / 'profiles/account2.json').recognize(Image.open(path).convert('RGB'))
        self.assertEqual((o.state, o.facts.get('dungeon'), o.facts.get('repeat')), ('dungeon_restart', 'dragon', '10'))


class DimensionRepeatTen(unittest.TestCase):
    def test_real_inferas_x10_frame_reads_repeat_ten(self):
        path = DIR / 'account3-dimension-x10.png'
        if not path.exists(): self.skipTest('frame required')
        from swmanager.vision import Recognizer
        r = Recognizer(ROOT / 'profiles/account3.json'); r.dimension.enabled = True
        o = r.recognize(Image.open(path).convert('RGB'))
        self.assertEqual(o.state, 'dimension_preparation')
        self.assertEqual((o.facts.get('repeat'), o.facts.get('red_cost')), (10, 5))


class ExplorationLateSaleWarning(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.c = self.w.exploration_cycle
        self.c.begin()
        self.c.task.update(operation='op1', operation_kind='sale', financial_at=time.time())

    def test_grid_shown_again_right_after_the_sale_waits(self):
        o = Observation('exploration_selection', {'xy': [668, 494], 'targets': 1}, {})
        self.assertTrue(self.c.tick(o, 0))
        self.assertFalse(self.w.paused.is_set())

    def test_grid_still_there_after_fifteen_seconds_pauses(self):
        self.c.task['financial_at'] = time.time() - 20
        o = Observation('exploration_selection', {'xy': [668, 494], 'targets': 1}, {})
        self.c.tick(o, 0)
        self.assertEqual(self.w.reason, 'exploration_sale_incomplete')

    def test_grid_right_after_the_warning_confirmation_waits(self):
        # 09:10 account1: the operation began long ago (before a restart); the
        # warning was confirmed just now and the grid showed again.
        self.c.task.update(financial_at=time.time() - 900, warning_at=time.time())
        o = Observation('exploration_selection', {'xy': [668, 494], 'targets': 1}, {})
        self.assertTrue(self.c.tick(o, 0))
        self.assertFalse(self.w.paused.is_set())

    def test_real_gem_warning_is_the_exploration_sale_warning(self):
        path = DIR / 'account1-exploration-gem-warning.png'
        if not path.exists(): self.skipTest('frame required')
        from swmanager.vision import Recognizer
        r = Recognizer(ROOT / 'profiles/account1.json'); r.exploration.enabled = True
        self.assertEqual(r.recognize(Image.open(path).convert('RGB')).state, 'exploration_sale_warning')


if __name__ == '__main__':
    unittest.main()
