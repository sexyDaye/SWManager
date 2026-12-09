"""2026-11-08: a completed dungeon serviced from the RTA lobby closed at energy 1.

User policy: buy 300 energy only when short, then restart; never when energy suffices.
"""
import time, unittest
from unittest.mock import Mock
from swmanager.vision import Observation
import test_safety as fixture
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

FINISHED = {'dungeon': 'death', 'battle_supported': True, 'energy_shortage': 'true', 'energy': '1',
            'arena_layout': 'dungeon_energy_result', 'arena_xy': [934, 80]}


class RtaDungeonRechargeTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.rec.profile['actions'].setdefault('close_repeat_world', [4, 5])
        self.service = {'phase': 'settling', 'at': time.time()}
        self.w.world_cycle = Mock(task={'dungeon_service': self.service}, active=False)
        self.w.world_cycle.process_start.return_value = False
        self.w.world_cycle.leave_for_activity.return_value = False

    def finish(self, facts):
        self.w.expected = {'finished_no_sale'}; self.w.deadline = 1e9
        self.f.screen('finished', facts, 100)

    def test_short_energy_buys_before_restart(self):
        self.finish(FINISHED)
        self.assertEqual(self.w.last_action, 'open_charge')
        self.assertEqual(self.service['phase'], 'charging')
        self.assertEqual(self.service['target'], 'death')

    def test_enough_energy_restarts_without_buying(self):
        self.finish({**FINISHED, 'energy': '223', 'energy_shortage': None})
        self.assertEqual(self.w.last_action, 'restart')
        self.assertNotEqual(self.service['phase'], 'charging')

    def test_recharge_disabled_or_blocked_still_closes(self):
        self.w.account['recharge']['enabled'] = False
        self.finish(FINISHED)
        self.assertEqual(self.w.last_action, 'close_repeat_world')

    def test_after_one_purchase_a_still_short_screen_closes_instead_of_looping(self):
        self.service['charged'] = True
        self.finish(FINISHED)
        self.assertEqual(self.w.last_action, 'close_repeat_world')

    def test_charging_phase_lets_purchase_screens_through_and_resumes_on_result(self):
        self.service['phase'] = 'charging'
        self.assertFalse(self.w.rta_dungeon_service_holds(self.service, Observation('charge_method', {}, {}), 0))
        self.assertFalse(self.w.rta_dungeon_service_holds(self.service, Observation('shop', {}, {}), 0))
        self.assertFalse(self.w.rta_dungeon_service_holds(self.service, Observation('finished', FINISHED, {}), 0))
        self.assertEqual(self.service['phase'], 'settling')
        self.assertTrue(self.service['charged'])


if __name__ == '__main__':
    unittest.main()


class ServiceTimeoutTests(unittest.TestCase):
    """2026-11-10: both accounts paused mid World Arena when a dungeon service took over 120 s."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.service = {'phase': 'charging', 'at': time.time() - 121}
        self.w.world_cycle = Mock(task={'dungeon_service': self.service}, active=False)
        self.w.streak = 2

    def test_village_timeout_folds_the_service_without_pausing(self):
        self.service['phase'] = 'opening'
        self.assertTrue(self.w.rta_dungeon_service_holds(self.service, Observation('dungeon_home', {'menu': 'repeat'}, {}), 100))
        self.w.world_cycle.finish_dungeon_service.assert_called_once()
        self.assertFalse(self.w.paused.is_set())
        self.assertGreater(self.w.world_cycle.task['dungeon_service_retry_at'], time.time() + 1000)

    def test_charge_dialog_timeout_closes_it_once_then_cancels(self):
        o = Observation('charge_method', {'charge_close_xy': [743, 157]}, {})
        self.w.rec.observation = o
        self.assertTrue(self.w.rta_dungeon_service_holds(self.service, o, 100))
        self.assertEqual((self.w.last_action, self.service['phase']), ('close_service_energy_notice', 'canceling'))
        self.assertFalse(self.w.paused.is_set())
        self.service['at'] = time.time() - 121                       # still stuck after the fold
        self.w.rta_dungeon_service_holds(self.service, o, 300)
        self.assertTrue(self.w.paused.is_set())

    def test_unresolved_purchase_still_pauses(self):
        self.w.operation = 'op'
        self.w.rta_dungeon_service_holds(self.service, Observation('shop', {}, {}), 100)
        self.assertTrue(self.w.paused.is_set())


if __name__ == '__main__':
    unittest.main()
