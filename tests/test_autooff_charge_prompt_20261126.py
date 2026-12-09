"""2026-11-26 user reports (all accounts):
1. account1 16:13-18:16: a '대전' battle started with auto off; its frame lacked the
   top-right marker every arena_battle_off rule requires -> 'unknown' -> paused 2 h.
2. account2 19:08: after a pause the Inferas batch reopened with 3 red energy; the
   stage button raised '차원홀 에너지가 부족합니다. 지금 바로 충전하시겠습니까?'.
   User: never charge; answer 아니오 and close.
"""
import glob
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image
from swmanager.arena import ArenaVision
from swmanager.dimension import DimensionCycle
from swmanager.vision import Observation
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'evidence/arena-auto-off-20261126'


class AutoOffVision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = ArenaVision(ROOT / 'profiles', {})

    def test_stuck_frame_reads_auto_off(self):
        im = Image.open(FIX / 'account1-1126-1616-auto-off-no-gem.png').convert('RGB')
        self.assertIsNone(self.v.facts(im).get('state'))          # the old rules missed it
        self.assertEqual(self.v.battle_auto_off(im), [183, 528])

    def test_auto_on_battles_and_lists_are_not_auto_off(self):
        frames = (glob.glob(str(ROOT / 'qa-native/arena-focus-20261119/*.png'))
                  + glob.glob(str(ROOT / 'evidence/arena-match-20261110/*.png')))
        self.assertTrue(frames)
        for p in frames:
            with self.subTest(p=Path(p).name):
                self.assertIsNone(self.v.battle_auto_off(Image.open(p).convert('RGB')))

    def test_failure_never_raises(self):
        self.assertIsNone(self.v.battle_auto_off(None))


class AutoOffCycle(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True
        self.w.rec.arena = SimpleNamespace(battle_auto_off=lambda image: [183, 528])
        self.w.last_image = Image.new('RGB', (32, 32))
        self.a.open_completed_badge = lambda *args: False
        self.a.set_phase('drain')

    def see_unknown(self, now):
        o = Observation('unknown', {}, {})
        self.w.rec.observation = o; self.w.streak = 2
        return self.a.tick(o, now)

    def test_unknown_auto_off_battle_after_our_start_enables_auto(self):
        for account in ('account1', 'account2', 'account3'):
            with self.subTest(account=account):
                self.w.id = account
                self.a.pending_start = True; self.a.auto_clicked = False; self.a.auto_attempts = 0
                self.a.last_input = -1e9; self.a.last_tap = None
                taps = len(self.f.adb.taps)
                self.see_unknown(1000)
                self.assertEqual(self.w.last_action, 'arena_auto')
                self.assertEqual(len(self.f.adb.taps), taps + 1)
                self.assertTrue(self.a.auto_clicked)
                self.assertFalse(self.w.store.flag(account, 'arena_unknown_since'))

    def test_no_auto_tap_without_our_battle_start_or_after_auto(self):
        for pending, auto in ((False, False), (True, True)):
            self.a.pending_start = pending; self.a.auto_clicked = auto; self.a.last_input = -1e9
            taps = len(self.f.adb.taps)
            self.see_unknown(2000)
            self.assertEqual(len(self.f.adb.taps), taps)

    def test_no_auto_tap_when_the_frame_is_not_auto_off(self):
        self.w.rec.arena = SimpleNamespace(battle_auto_off=lambda image: None)
        self.a.pending_start = True; self.a.auto_clicked = False; self.a.last_input = -1e9
        taps = len(self.f.adb.taps)
        self.see_unknown(3000)
        self.assertEqual(len(self.f.adb.taps), taps)


class RedShortInferas(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.c = DimensionCycle(self.w); self.c.start('inferath')
        self.c.task['automatic'] = True; self.c.save()

    def obs(self, state, evidence=None, **facts):
        return Observation(state, facts, evidence or {})

    def listing(self, **extra):
        return self.obs('dimension_list', region='inferath', guardian_selected=True, stage=5, locked=False,
                        unlocked=True, red_cost=5, start_xy=[830, 489], close_xy=[899, 51], **extra)

    def test_low_red_energy_closes_the_list_instead_of_the_stage_button(self):
        self.c.task.update(red_energy=3, energy_updated=time.time())
        self.assertEqual(self.c.decide(self.listing())[0], 'dimension_close_list')
        self.assertEqual(self.c.task['phase'], 'exit_sale')
        self.assertEqual(self.c.task['exit_reason'], 'red_energy_short_before_start')

    def test_enough_or_unknown_red_energy_still_starts(self):
        for red in (5, 120, None):
            self.c.start_task = None
            self.c.task.update(enabled=True, phase='navigate', red_energy=red, energy_updated=time.time())
            self.c.task.pop('exit_reason', None)
            self.assertEqual(self.c.decide(self.listing())[0], 'dimension_choose_five', red)

    def test_stale_reading_does_not_block(self):
        self.c.task.update(red_energy=3, energy_updated=time.time() - 3600)
        self.assertEqual(self.c.decide(self.listing())[0], 'dimension_choose_five')

    def test_low_red_energy_cancels_the_preparation(self):
        self.c.task.update(red_energy=2, energy_updated=time.time())
        o = self.obs('dimension_preparation', region='inferath', stage=5, red_cost=5, repeat=30,
                     start_xy=[869, 424], cancel_xy=[870, 515])
        self.assertEqual(self.c.decide(o)[0], 'dimension_cancel_preparation')
        self.assertEqual(self.c.task['phase'], 'exit_sale')

    def test_stale_inflight_on_preparation_closes_it(self):
        # 2026-12-02 21:27 다에: batch ended on red energy 7, reopen reached the preparation with inflight set
        self.c.task.update(red_energy=7, energy_updated=time.time(), phase='running', inflight=True)
        o = self.obs('dimension_preparation', region='inferath', stage=5, red_cost=5, repeat=30,
                     start_xy=[869, 424], cancel_xy=[870, 515])
        self.assertIsNone(self.c.decide(o))                       # first sight: wait
        self.c.task['prep_inflight_since'] = time.time() - 200   # 3+ min on this screen
        self.assertEqual(self.c.decide(o)[0], 'dimension_cancel_preparation')
        self.assertFalse(self.c.task.get('inflight'))
        self.assertEqual(self.c.task['exit_reason'], 'stale_inflight_on_preparation')

    def test_fresh_start_tap_still_waits(self):
        self.c.task.update(red_energy=120, energy_updated=time.time(), phase='starting', inflight=True,
                           start_tap_at=time.time() - 20)
        o = self.obs('dimension_preparation', region='inferath', stage=5, red_cost=5, repeat=30,
                     start_xy=[869, 424], cancel_xy=[870, 515])
        self.assertIsNone(self.c.decide(o))

    def test_charge_prompt_answers_no_for_every_account(self):
        prompt = {'sale_yes': 0.99993, 'sale_no': 0.99982, 'sale_question': 0.8731}
        for account in ('account1', 'account2', 'account3'):
            with self.subTest(account=account):
                self.w.id = account
                self.c.task.update(enabled=True, phase='navigate'); self.c.task.pop('exit_reason', None)
                self.c.last_input = -1e9; self.c.attempts = 0; self.c.last_key = None
                self.w.arena_cycle.last_input = -1e9; self.w.arena_cycle.last_tap = None
                o = self.obs('unknown', prompt)
                self.w.rec.observation = o; self.w.streak = 2
                taps = len(self.f.adb.taps)
                self.c.tick(o, 100 + len(account))
                self.assertEqual(self.w.last_action, 'dimension_decline_charge')
                self.assertEqual(len(self.f.adb.taps), taps + 1)
                self.assertEqual(self.c.task['phase'], 'exit_sale')
                self.assertEqual(self.c.task['exit_reason'], 'red_energy_charge_prompt_declined')

    def test_sale_question_and_running_batch_are_not_charge_prompts(self):
        sale = {'sale_yes': 0.9999, 'sale_no': 0.9999, 'sale_question': 0.99}
        self.assertFalse(DimensionCycle.charge_prompt(self.obs('unknown', sale)))
        self.assertFalse(DimensionCycle.charge_prompt(self.obs('sell_confirm', {'sale_yes': 1, 'sale_no': 1})))
        self.c.task.update(phase='running'); self.c.last_start_tap = None
        o = self.obs('unknown', {'sale_yes': 0.9999, 'sale_no': 0.9999, 'sale_question': 0.8})
        self.w.rec.observation = o; self.w.streak = 2
        taps = len(self.f.adb.taps)
        self.c.tick(o, 500)
        self.assertEqual(len(self.f.adb.taps), taps)


class ExplorationYieldsToInferas(unittest.TestCase):
    """2026-11-26 19:34-19:37 account1: a probe claim counted the open Inferas
    window (dimension_running) as unknown for 180 s and paused."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.c = self.w.exploration_cycle
        self.d = DimensionCycle(self.w); self.d.start('inferath'); self.w.dimension_cycle = self.d
        self.c.begin()

    def running(self, region='inferath'):
        return Observation('dimension_running', {'region': region, 'stage': 5, 'count': 17, 'red_energy': 19}, {})

    def test_running_batch_takes_the_screen_from_an_unstarted_claim(self):
        o = self.running(); self.f.rec.observation = o
        self.assertTrue(self.c.release_for_repeat(o))
        self.assertFalse(self.c.active); self.assertEqual(self.c.task['suspended_by'], 'normal_repeat')
        self.assertFalse(self.f.adb.taps)

    def test_paused_account_recovers_without_input(self):
        o = self.running(); self.f.rec.observation = o
        self.c.task['unknown_since'] = time.time() - 1000
        self.w.pause('exploration_screen_unverified')
        self.assertTrue(self.c.recover(o)); self.assertFalse(self.w.paused.is_set())
        self.assertFalse(self.f.adb.taps)

    def test_other_region_inactive_batch_or_started_claim_keep_the_claim(self):
        o = self.running('karzhan'); self.f.rec.observation = o
        self.assertFalse(self.c.release_for_repeat(o))
        o = self.running(); self.f.rec.observation = o
        self.c.task['start_sent'] = True
        self.assertFalse(self.c.release_for_repeat(o)); self.c.task.pop('start_sent')
        self.d.task['enabled'] = False
        self.assertFalse(self.c.release_for_repeat(o))
        self.assertTrue(self.c.active)


if __name__ == '__main__':
    unittest.main()
