"""2026-12-11 09:03 account3 (칸다소바, user: "근데 칸다소바 게임화면 확인이 필요하다는데"): yesterday's karzhan
batch left 'inflight' set; on the preparation screen the stale start was closed (08:59:34) and the exit went
regions -> close_result -> village -> repeat menu -> world map, then waited 180 s for a sale that never comes
(dimension_screen_unverified). Exits without a batch result leave through the world tab. All accounts."""
import time
import unittest
from pathlib import Path

from swmanager.dimension import DimensionCycle, NO_SALE_EXITS
from swmanager.vision import Observation
import test_safety as fixture


class NoSaleExit(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.c = DimensionCycle(self.w); self.c.start('karzhan')

    def obs(self, state, **facts):
        return Observation(state, facts, {})

    def test_stale_start_exit_leaves_through_the_world_tab(self):
        t = self.c.task
        t.update(inflight=True, start_tap_at=time.time() - 400, prep_inflight_since=time.time() - 400)
        prep = self.obs('dimension_preparation', region='karzhan', stage=5, red_cost=5, repeat=30,
                        start_xy=[869, 424], cancel_xy=[870, 515])
        self.assertEqual(self.c.decide(prep)[0], 'dimension_cancel_preparation')
        self.assertEqual(t['exit_reason'], 'stale_inflight_on_preparation')
        self.assertEqual(self.c.decide(self.obs('dimension_list', region='karzhan', close_xy=[899, 51]))[0],
                         'dimension_close_list')
        self.assertEqual(self.c.decide(self.obs('dimension_regions', regions={}))[0], 'dimension_world_tab')
        self.assertIsNone(self.c.decide(self.obs('dungeon_world', raid_available=True)))
        self.assertEqual(t['phase'], 'exited')                       # done, no 180 s wait
        self.assertFalse(t['enabled'])

    def test_red_short_before_start_is_a_no_sale_exit(self):
        self.assertIn('red_energy_short_before_start', NO_SALE_EXITS)
        self.c.short_exit('red_energy_short_before_start')
        self.assertEqual(self.c.decide(self.obs('dimension_regions', regions={}))[0], 'dimension_world_tab')

    def test_an_exit_after_a_batch_still_waits_for_its_sale(self):
        self.c.begin_exit()                                           # red_energy_exhausted: a result to sell
        self.assertEqual(self.c.decide(self.obs('dimension_regions', regions={}))[0], 'dimension_close_result')
        self.assertIsNone(self.c.decide(self.obs('dungeon_world', raid_available=True)))
        self.assertNotEqual(self.c.task['phase'], 'exited')


TICKER = Path(__file__).resolve().parents[1] / ('data-runtime/screens/9b1b56bed4f94201888650a45a94da6c/'
                                                '837a908f31254b07a7537659e9be222c.png')


class UntitledPreparation(unittest.TestCase):
    """2026-12-10 16:03 account2 (15:46 account1 alike): after the verified 5-stage tap the chat ticker covered the
    stage title; the preparation read 'observing' for 3 minutes and the batch paused unverified."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.c = DimensionCycle(self.w); self.c.start('inferath')

    untitled = Observation('dimension_observing', {'preparation_untitled': True, 'repeat_thirty': True,
                                                   'cancel_xy': [870, 515]}, {})

    def choose_five(self):
        o = Observation('dimension_list', {'region': 'inferath', 'guardian_selected': True, 'stage': 5,
                                           'locked': False, 'unlocked': True, 'red_cost': 5, 'start_xy': [830, 489],
                                           'close_xy': [899, 51]}, {})
        self.c.task['red_energy'] = 150
        self.assertEqual(self.c.decide(o)[0], 'dimension_choose_five')

    def test_own_stage_tap_starts_through_the_covered_title(self):
        self.choose_five()
        self.assertEqual(self.c.decide(self.untitled), ('dimension_start', [869, 424]))

    def test_without_our_own_recent_tap_it_waits(self):
        self.assertIsNone(self.c.decide(self.untitled))                     # never tapped
        self.choose_five()
        self.c.task['chose_five']['at'] -= 400
        self.assertIsNone(self.c.decide(self.untitled))                     # too old
        self.c.task['chose_five'] = {'region': 'karzhan', 'at': time.time()}
        self.assertIsNone(self.c.decide(self.untitled))                     # another region

    def test_exit_cancels_without_a_title(self):
        self.c.begin_exit()
        self.assertEqual(self.c.decide(self.untitled), ('dimension_cancel_preparation', [870, 515]))

    @unittest.skipUnless(TICKER.is_file(), 'local pause screenshot')
    def test_ticker_frame_reads_as_untitled_preparation(self):
        from PIL import Image
        from swmanager.dimension import DimensionVision
        from swmanager.framecache import normalized
        image = Image.open(TICKER).convert('RGB')
        f = DimensionVision('profiles').facts(image, normalized(image))
        self.assertEqual((f['state'], f['preparation_untitled'], f['repeat_thirty']),
                         ('dimension_observing', True, True))


if __name__ == '__main__':
    unittest.main()
