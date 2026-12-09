"""2026-11-09 14:2x: both accounts paused for a screen check.

account1: the frame right after closing the energy-shortage result still showed
the result, the sale flow tapped 'sell' on it and hit the home map (차원의 문).
account2: the shop crystal balance '7,242' was unreadable (weak '4'/'7' glyphs).
"""
import time
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer, Observation
from swmanager import arena as arena_module
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]


class ResultCloseSettleTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle

    def step(self, o, t):
        self.w.rec.observation = o; self.w.streak = 2
        return self.a.tick(o, t)

    def result(self):
        return Observation('finished', {'arena_layout': 'dungeon_energy_result', 'arena_xy': [934, 80],
                                        'energy_shortage': 'true', 'energy': '3'}, {})

    def test_stale_result_frame_after_close_is_held_not_sold(self):
        w = self.w; w.crystal_blocked = True; w.expected = {'finished_no_sale'}
        self.assertTrue(self.step(self.result(), 100))
        self.assertEqual(w.last_action, 'close_energy_result')
        taps = len(self.f.adb.taps)
        self.assertTrue(self.step(self.result(), 100.7))      # engine must not act
        self.assertEqual(len(self.f.adb.taps), taps)
        self.assertTrue(self.a.energy_return)

    def test_result_still_open_after_settle_window_returns_to_original_owner(self):
        w = self.w; w.crystal_blocked = True; w.expected = {'finished_no_sale'}
        self.step(self.result(), 100)
        self.a.result_closed_at = time.monotonic() - arena_module.RESULT_CLOSE_SETTLE_SECONDS - 1
        self.assertFalse(self.step(self.result(), 110))
        self.assertFalse(self.a.energy_return)


class LowEnergyRestartTests(unittest.TestCase):
    """14:53 account1 paused remote_command_timeout: low energy, no funds, no hold after restart."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.a.next_probe = 1e9

    def home(self, energy):
        o = Observation('dungeon_home', {'menu': 'basic', 'energy': energy, 'wings': 0,
                                         'arena_layout': 'arena_home_basic', 'arena_action': 'arena_world',
                                         'arena_xy': [563, 508]}, {})
        self.w.rec.observation = o; self.w.streak = 2
        return o

    def test_blocked_low_energy_home_enters_hold_and_drops_idle_entry(self):
        self.w.crystal_blocked = True
        self.w.remote_ticket = {'id': 'initial-a1', 'action': 'dungeon:death', 'initial': True,
                                'phase': 'requested', 'expires': 1e9, 'callback': lambda *a: None}
        self.assertTrue(self.a.tick(self.home(13), 100))
        self.assertTrue(self.a.energy_hold)
        self.assertIsNone(self.w.remote_ticket)

    def test_user_dungeon_command_is_not_dropped(self):
        self.w.crystal_blocked = True
        ticket = {'id': 'cmd', 'action': 'dungeon:death', 'phase': 'requested', 'expires': 1e9, 'callback': lambda *a: None}
        self.w.remote_ticket = ticket
        self.a.tick(self.home(13), 100)
        self.assertIs(self.w.remote_ticket, ticket)
        self.assertFalse(self.a.energy_hold)

    def test_funds_available_or_enough_energy_does_not_hold(self):
        self.w.crystal_blocked = False
        self.a.tick(self.home(13), 100); self.assertFalse(self.a.energy_hold)
        self.w.crystal_blocked = True
        self.a.tick(self.home(120), 102); self.assertFalse(self.a.energy_hold)


class IdleFacilityTests(unittest.TestCase):
    def test_zoomed_idle_village_finds_battle_facility(self):
        for name in ('account1-home-idle.png', 'account1-home-idle-2.png'):
            im = Image.open(ROOT / 'evidence/idle-facility-20261109' / name).convert('RGB')
            o = Recognizer(ROOT / 'profiles/account1.json').recognize(im)
            self.assertEqual(o.state, 'dungeon_home')
            x, y = o.facts['facility_button']
            self.assertTrue(680 <= x <= 740 and 390 <= y <= 450, (x, y))   # the portal facility


class ShopBalanceTests(unittest.TestCase):
    def test_balance_7242_is_read_on_both_accounts(self):
        im = Image.open(ROOT / 'evidence/balance-7242-20261109/shop-7242.png').convert('RGB')
        for account in (1, 2):
            o = Recognizer(ROOT / f'profiles/account{account}.json').recognize(im)
            self.assertEqual(o.state, 'shop')
            self.assertEqual(o.facts.get('balance'), '7242', account)
            self.assertEqual(o.facts.get('energy'), '6')


class EnergyHoldLabelTests(unittest.TestCase):
    """User 2026-11-09: '왜 계속 입장준비야? 번개회복대기라고 명시하던지'."""
    def status(self, **extra):
        return {'id': 'account1', 'name': 'account1', 'state': 'dungeon_home', 'paused': False,
                'reason': 'energy_hold', 'energy_hold': True, 'arena_phase': '', 'dungeon': 'death',
                'energy': 2, 'wings': 0, 'last_seen': time.time(), 'recharge_min_crystals': 2000,
                'progress': {}, **extra}

    def test_hold_reads_energy_wait_not_entry_preparation(self):
        from swmanager.reports import readable_summary
        c = readable_summary(self.status())
        self.assertEqual(c['headline'], '번개 회복 대기')
        self.assertEqual(c['badge'], '번개 회복 대기')
        self.assertNotIn('입장 준비', c['progress'])

    def test_card_shows_red_energy_next_to_energy(self):
        # User 2026-11-09: GUI and Kakao reports show the red energy count too.
        from swmanager.reports import readable_summary
        c = readable_summary(self.status(energy=49, energy_updated=time.time(), wings_updated=time.time(),
                                         red_energy=88, red_energy_updated=time.time()))
        self.assertEqual(c['resources'], '번개 49 · 붉은 번개 88 · 날개 0개')

    def test_arena_drain_during_hold_keeps_arena_label(self):
        from swmanager.reports import readable_summary
        c = readable_summary(self.status(state='arena_rivals', arena_phase='drain'))
        self.assertIn('아레나', c['title'])


if __name__ == '__main__':
    unittest.main()
