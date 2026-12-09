"""2026-12-07 15:12 다에 (user "다에는 왜 멈췄니? 자꾸이러네"): an idle dungeon return created on a
dungeon_return frame during the energy hold reached the held home without energy_hold_return; the hold
owned the home and the ticket expired (remote_command_timeout). Design 04, 2026-12-07 section."""
import unittest
from swmanager.vision import Observation
import test_safety as fixture


class HeldHomeDropsIdleTicket(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.a.enter_energy_hold('insufficient_crystals'); self.a.mark_hold_settled(); self.a.next_probe = 1e9

    def ticket(self, **extra):
        self.w.remote_ticket = {'id': 'initial-' + self.w.id, 'action': 'dungeon:death', 'initial': True,
                                'callback': lambda *a: None, 'phase': 'requested', 'expires': 1e12, **extra}

    def step(self, facts):
        o = Observation('dungeon_home', facts, {})
        self.w.rec.observation = o; self.w.streak = 2
        return self.a.tick(o, 100)

    def home(self, **facts):
        return {'menu': 'basic', 'arena_layout': 'arena_home_basic', 'arena_action': 'arena_world',
                'arena_xy': [563, 508], 'energy': 30, 'wings': 2, **facts}

    def test_idle_ticket_is_cancelled_on_the_held_home(self):
        self.ticket()
        taps = len(self.f.adb.taps)
        self.assertTrue(self.step(self.home()))
        self.assertIsNone(self.w.remote_ticket)
        self.assertEqual(len(self.f.adb.taps), taps)
        self.assertFalse(self.w.paused.is_set())
        self.assertTrue(self.a.energy_hold)          # still waiting for 50

    def test_flicker_facility_button_also_cancels(self):
        self.ticket()
        self.assertTrue(self.step(self.home(facility_button=[653, 434])))
        self.assertIsNone(self.w.remote_ticket)

    def test_user_dungeon_request_keeps_its_own_route(self):
        self.w.remote_ticket = {'id': 'u1', 'action': 'dungeon:dragon', 'callback': lambda *a: None,
                                'phase': 'requested', 'expires': 1e12}
        self.assertTrue(self.step(self.home()))
        self.assertIsNone(self.w.remote_ticket)       # existing branch: request accepted, waits for 50
        self.assertEqual(self.w.store.flag(self.w.id, 'dungeon'), 'dragon')

    def test_at_fifty_the_hold_releases_and_ticket_stays(self):
        self.ticket()
        self.step(self.home(energy=50))
        self.assertIsNone(self.a.energy_hold)
        self.assertIsNotNone(self.w.remote_ticket)


if __name__ == '__main__':
    unittest.main()
