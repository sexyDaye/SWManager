"""2026-11-09: 'waiting for energy' must not stop the 10-minute Arena wing drain."""
import unittest
from swmanager.vision import Observation
import test_safety as fixture
from swmanager.arena import ENERGY_HOLD_RESUME


class EnergyHoldTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True

    def step(self, state, facts, now):
        o = Observation(state, facts, {})
        self.w.rec.observation = o; self.w.streak = 2
        return self.a.tick(o, now)

    def home(self, **facts):
        return {'arena_layout': 'arena_home_basic', 'arena_action': 'arena_world', 'arena_xy': [563, 508], **facts}

    def test_shortage_without_funds_holds_instead_of_pausing(self):
        self.w.crystal_blocked = True; self.a.energy_return = True
        self.assertTrue(self.step('dungeon_home', self.home(energy=21), 100))
        self.assertFalse(self.w.paused.is_set())
        self.assertTrue(self.a.energy_hold)
        self.assertTrue(self.w.store.flag(self.w.id, 'energy_hold'))

    def test_hold_drains_five_or_more_wings_immediately(self):
        self.a.enter_energy_hold('test')
        self.assertTrue(self.step('dungeon_home', self.home(energy=21, wings=10), 100))
        self.assertEqual(self.a.phase, 'drain')

    def test_hold_keeps_home_idle_below_five_wings_until_next_probe(self):
        self.a.enter_energy_hold('test'); self.a.next_probe = 1e9
        taps = len(self.f.adb.taps)
        self.assertTrue(self.step('dungeon_home', self.home(energy=21, wings=3), 100))
        self.assertEqual(len(self.f.adb.taps), taps)          # no dungeon re-entry
        self.assertFalse(self.a.phase)

    def test_hold_releases_when_energy_regenerates(self):
        self.a.enter_energy_hold('test'); self.a.next_probe = 1e9
        self.step('dungeon_home', self.home(energy=ENERGY_HOLD_RESUME, wings=3), 100)
        self.assertIsNone(self.a.energy_hold)
        self.assertFalse(self.w.store.flag(self.w.id, 'energy_hold'))


if __name__ == '__main__':
    unittest.main()


class HoldSettlesCompleteTests(EnergyHoldTests):
    """User 2026-11-11: below 50 energy wait, 50+ run, COMPLETE always sells runes."""
    def test_resume_level_is_fifty(self):
        self.assertEqual(ENERGY_HOLD_RESUME, 50)

    def test_complete_badge_is_not_owned_by_the_hold(self):
        self.a.enter_energy_hold('test'); self.a.next_probe = 1e9
        facts = self.home(energy=30, wings=3, dungeon_complete=True, dungeon_complete_xy=[519, 354],
                          facility_button=[519, 354])
        self.assertFalse(self.step('dungeon_home', facts, 100))   # engine may open it
        self.assertTrue(self.a.energy_hold.get('settling'))

    def test_settled_complete_stays_idle(self):
        self.a.enter_energy_hold('test'); self.a.next_probe = 1e9
        self.a.mark_hold_settled()
        facts = self.home(energy=30, wings=3, dungeon_complete=True, facility_button=[519, 354])
        self.assertTrue(self.step('dungeon_home', facts, 100))

    def test_no_restart_below_fifty_after_sale(self):
        self.a.enter_energy_hold('test')
        self.w.remote_ticket = None
        self.assertTrue(self.w.hold_blocks_restart(Observation('finished', {'energy': '30'}, {})))
        self.assertFalse(self.w.hold_blocks_restart(Observation('finished', {'energy': '55'}, {})))

    def test_no_hold_never_blocks_restart(self):
        self.assertFalse(self.w.hold_blocks_restart(Observation('finished', {'energy': '3'}, {})))


class HoldSaleFlowTests(EnergyHoldTests):
    def test_empty_sale_during_hold_closes_instead_of_restart(self):
        w = self.w; w.cfg['arena_rivals_enabled'] = False
        w.crystal_blocked = True; w.balance_probe_due = False; w.next_balance_probe = 1e20
        self.a.enter_energy_hold('test')
        w.expected = {'finished_no_sale'}; w.deadline = 100
        w.rec.profile['actions']['close_repeat_world'] = [4, 5]
        w.rec.observation = Observation('finished', {'energy': '27', 'energy_shortage': 'true'}, {})
        w.tick(0); w.tick(.1)
        self.assertEqual(w.last_action, 'close_repeat_world')
        self.assertTrue(self.a.energy_hold.get('settled'))

    def test_empty_sale_during_hold_with_fifty_restarts(self):
        w = self.w; w.cfg['arena_rivals_enabled'] = False
        w.crystal_blocked = True; w.balance_probe_due = False; w.next_balance_probe = 1e20
        self.a.enter_energy_hold('test')
        w.expected = {'finished_no_sale'}; w.deadline = 100
        w.rec.observation = Observation('finished', {'energy': '50'}, {})
        w.tick(0); w.tick(.1)
        self.assertEqual(w.last_action, 'restart')


class HoldOpenBattleMenuTests(EnergyHoldTests):
    """19:18 account1: the open battle menu hid the COMPLETE badge for 45 min."""
    def test_open_battle_menu_is_handed_to_the_repeat_check(self):
        self.a.enter_energy_hold('test'); self.a.next_probe = 1e9
        facts = {'menu': 'repeat', 'arena_layout': 'arena_home_repeat', 'arena_action': 'arena_deselect',
                 'arena_xy': [218, 420], 'energy': 16, 'wings': 1, 'deselect_xy': [304, 425]}
        self.assertFalse(self.step('dungeon_home', facts, 100))

    def test_after_settling_the_open_menu_stays_idle(self):
        self.a.enter_energy_hold('test'); self.a.next_probe = 1e9
        self.a.mark_hold_settled()
        facts = {'menu': 'repeat', 'arena_layout': 'arena_home_repeat', 'arena_action': 'arena_deselect',
                 'arena_xy': [218, 420], 'energy': 16, 'wings': 1}
        self.assertTrue(self.step('dungeon_home', facts, 100))


class HoldInitialTicketTests(EnergyHoldTests):
    def test_initial_entry_after_empty_sale_closes_below_fifty(self):
        from swmanager.dungeons import transition
        w = self.w
        self.a.enter_energy_hold('test')
        w.remote_ticket = {'id': 'initial-x', 'action': 'dungeon:death', 'initial': True,
                           'callback': lambda *a: None, 'phase': 'requested', 'expires': 1e12}
        w.expected = {'finished_no_sale'}
        action = transition(w, Observation('finished', {'energy': '16', 'dungeon': 'death'}, {}))
        self.assertEqual(action, ('close_repeat_world', None))
        self.assertIsNone(w.remote_ticket)
        self.assertTrue(self.a.energy_hold.get('settled'))

    def test_initial_entry_at_fifty_restarts_normally(self):
        from swmanager.dungeons import transition
        w = self.w
        self.a.enter_energy_hold('test')
        w.remote_ticket = {'id': 'initial-x', 'action': 'dungeon:death', 'initial': True,
                           'callback': lambda *a: None, 'phase': 'requested', 'expires': 1e12}
        w.expected = {'finished_no_sale'}
        action = transition(w, Observation('finished', {'energy': '60', 'dungeon': 'death'}, {}))
        self.assertEqual(action[0], 'select_dungeon')
