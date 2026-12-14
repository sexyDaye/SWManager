"""2026-12-14 user "카이로스던전 용의던전 8시간으로 해주면돼": 칸다소바 (account3 identity 'hunik') has 이계 던전·이계
레이드 locked, so the chaos5 raid entry was never found (raid_entry_unverified since 12-11). Its exploration target is
'kairos_dragon8': lobby '카이로스 던전' -> 용의 던전 -> 8 hours, verified on screen (design 06 12-14 14:1x)."""
import time
import unittest
from pathlib import Path
from PIL import Image
from tests import test_safety
from swmanager import exploration
from swmanager.vision import Observation, Recognizer

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'tests/data/explore-kairos-dragon-20261214'
DRAGON = {'xy': [652, 483], 'hours': 8, 'cost': 500, 'eight_selected': True, 'eight_xy': [800, 394], 'kairos': 'dragon'}


def recognize(account, image):
    r = Recognizer(ROOT / f'profiles/{account}.json'); r.exploration.enabled = True
    return r.recognize(image)


class KairosDragonFrames(unittest.TestCase):
    def test_locked_raid_lobby_offers_only_the_kairos_entry_on_all_profiles(self):
        im = Image.open(DATA / 'lobby-locked-raid-1000.png').convert('RGB')
        for a in ('account1', 'account2', 'account3'):
            o = recognize(a, im)
            self.assertEqual(o.state, 'exploration_lobby', a)
            self.assertEqual(o.facts.get('kairos_xy'), [832, 182], a)
            self.assertNotIn('raid_xy', o.facts, a)

    def test_old_dragon_window_is_the_verified_eight_hour_view(self):
        # profiles/templates/exploration/preparation.png: the Kairos window of the old (11월 초) 용의 던전 심연 Hard target.
        im = Image.open(ROOT / 'profiles/templates/exploration/preparation.png').convert('RGB')
        for a in ('account1', 'account2', 'account3'):
            o = recognize(a, im)
            self.assertEqual((o.state, o.facts), ('exploration_preparation', DRAGON), a)


class KairosDragonTarget(unittest.TestCase):
    def setUp(self):
        self.fx = test_safety.SafetyTests(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.w = self.fx.w; self.c = self.w.exploration_cycle; self.now = 10
        self.w.account['exploration'] = {'target': 'kairos_dragon8', 'recharge_enabled': False}
        self.c.begin()

    def step(self, state, facts=None):
        self.now += 3; self.w.streak = 2
        o = Observation(state, facts or {}, {})
        self.fx.rec.observation = o
        self.w.last_action = None
        self.c.tick(o, self.now)
        return self.w.last_action

    def test_managed_targets(self):
        self.assertTrue(exploration.managed({'exploration': {'target': 'kairos_dragon8'}}))
        self.assertTrue(exploration.managed({'exploration': {'target': 'chaos5'}}))
        self.assertFalse(exploration.managed({'exploration': {'target': 'giant'}}))
        self.assertFalse(exploration.managed({}))

    def test_lobby_opens_kairos_not_the_raid(self):
        self.c.task['phase'] = 'choose_raid'
        self.assertEqual(self.step('exploration_lobby', {'xy': [933, 81], 'kairos_xy': [832, 182], 'raid_xy': [826, 358]}),
                         'open_exploration_kairos')
        self.assertFalse(self.w.paused.is_set())

    def test_lobby_without_kairos_entry_leaves_without_pausing(self):
        self.assertEqual(self.step('exploration_lobby', {'xy': [933, 81], 'raid_xy': [826, 358]}), 'close_exploration_lobby')
        self.assertEqual((self.c.task['phase'], self.c.task['wait_reason']), ('exit', 'kairos_entry_unverified'))
        self.assertFalse(self.w.paused.is_set())

    def test_chaos_target_still_uses_the_raid_entry(self):
        self.w.account['exploration'] = {'target': 'chaos5'}
        self.c.task['phase'] = 'choose_raid'
        self.assertEqual(self.step('exploration_lobby', {'xy': [933, 81], 'kairos_xy': [832, 182], 'raid_xy': [826, 358]}),
                         'open_exploration_raid')

    def test_other_kairos_dungeon_selects_dragon(self):
        self.assertEqual(self.step('exploration_kairos', {'close_xy': [897, 52], 'dragon_xy': [250, 208]}),
                         'select_exploration_kairos_dragon')
        self.assertNotEqual(self.c.task.get('phase'), 'exit')

    def test_dragon_row_is_tapped_once_only(self):
        self.step('exploration_kairos', {'close_xy': [897, 52], 'dragon_xy': [250, 208]})
        self.c.attempts.clear()
        self.assertEqual(self.step('exploration_kairos', {'close_xy': [897, 52], 'dragon_xy': [250, 208]}),
                         'close_exploration_preparation')
        self.assertEqual(self.c.task['wait_reason'], 'kairos_target_unverified')
        self.assertFalse(self.w.paused.is_set())

    def test_first_frame_without_a_tap_does_not_use_the_row(self):
        """16:29 칸다소바: the first Kairos frame (streak 1) sends nothing; the mark must not be spent there."""
        o = Observation('exploration_kairos', {'close_xy': [897, 52], 'dragon_xy': [250, 208]}, {})
        self.fx.rec.observation = o
        self.now += 3; self.w.streak = 1; self.w.last_action = None
        self.c.tick(o, self.now)
        self.assertIsNone(self.w.last_action)
        self.assertNotIn('dragon_row_sent', self.c.task)
        self.assertEqual(self.step('exploration_kairos', o.facts), 'select_exploration_kairos_dragon')
        self.assertTrue(self.c.task['dragon_row_sent'])

    def test_eight_hour_box_that_never_selects_exits(self):
        facts = {**DRAGON, 'eight_selected': False}
        self.assertEqual(self.step('exploration_preparation', facts), 'select_exploration_eight_hours')
        self.c.attempts.clear()
        self.assertEqual(self.step('exploration_preparation', facts), 'select_exploration_eight_hours')
        self.c.attempts.clear()
        self.assertEqual(self.step('exploration_preparation', facts), 'close_exploration_preparation')
        self.assertEqual(self.c.task['wait_reason'], 'kairos_target_unverified')
        self.assertFalse(self.w.paused.is_set())

    def test_kairos_window_without_dragon_row_exits(self):
        self.assertEqual(self.step('exploration_kairos', {'close_xy': [897, 52]}), 'close_exploration_preparation')
        self.assertEqual(self.c.task['wait_reason'], 'kairos_target_unverified')

    def test_verified_dragon_eight_hours_starts(self):
        self.w.last_energy = 520
        self.assertEqual(self.step('exploration_preparation', DRAGON), 'start_exploration_eight_hours')
        self.assertTrue(self.c.task.get('start_sent'))
        self.assertTrue(self.c.task.get('verified_restart_target'))
        self.assertEqual(self.c.task.get('verified_raid_cost'), 500)

    def test_eight_hours_selected_first(self):
        self.assertEqual(self.step('exploration_preparation', {**DRAGON, 'eight_selected': False}),
                         'select_exploration_eight_hours')

    def test_no_crystal_permission_and_too_little_energy_does_not_press_start(self):
        self.w.last_energy = 298
        self.w.cfg['exploration_crystal_restart'] = False
        self.assertEqual(self.step('exploration_preparation', DRAGON), 'close_exploration_preparation')
        self.assertTrue(self.c.task.get('funds_wait'))
        self.assertEqual(self.c.task.get('wait_reason'), 'crystal_spending_disabled')
        self.assertFalse(self.c.task.get('start_sent'))

    def test_unverified_dragon_window_exits(self):
        self.assertEqual(self.step('exploration_preparation', {**DRAGON, 'kairos': None}), 'close_exploration_preparation')
        self.assertEqual(self.c.task['wait_reason'], 'kairos_target_unverified')
        self.assertEqual(self.step('exploration_preparation', {**DRAGON, 'cost': None}), 'close_exploration_preparation')

    def test_raid_screens_are_never_started_for_the_dragon_target(self):
        self.c.task['verified_restart_target'] = True
        self.assertEqual(self.step('exploration_raid_detail', {'xy': [742, 456], 'close_xy': [870, 36], 'raid': 'chaos',
                                                               'difficulty': 5}), 'close_exploration_raid_detail')
        self.assertEqual(self.step('exploration_duration', {'hours': 8, 'cost': 450, 'xy': [410, 416], 'eight_xy': [672, 303],
                                                            'close_xy': [591, 416], 'eight_selected': True}),
                         'close_exploration_preparation')
        self.assertFalse(self.c.task.get('start_sent'))

    def test_result_restart_only_for_the_dragon_eight_hours(self):
        self.c.task['sale_verified'] = True
        facts = {'xy': [534, 487], 'choose_dungeon_xy': [134, 487]}
        self.assertEqual(self.step('exploration_result_open', {**facts, 'raid': 'chaos', 'difficulty': 5, 'hours': 8}),
                         'choose_exploration_dungeon')
        self.c.attempts.clear()
        self.assertEqual(self.step('exploration_result_open', {**facts, 'kairos': 'dragon', 'hours': 8}),
                         'restart_exploration')

    def test_owner_request_accepted_for_the_dragon_target(self):
        got = []
        self.c.task = {}; self.c.save()
        self.assertIn(self.c.request('rq-1', lambda *a: got.append(a), source='remote'), {'queued', 'running'})
        self.w.account['exploration'] = {'target': 'giant'}
        with self.assertRaises(ValueError):
            self.c.request('rq-2', lambda *a: got.append(a), source='remote')


if __name__ == '__main__':
    unittest.main()
