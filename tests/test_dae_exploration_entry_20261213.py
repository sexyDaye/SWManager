"""2026-12-13 (user "다에조치해", "칸다소바는 왜 또 멈췄니").

15:33:57 다에: the energy hold tapped open_repeat for the idle death return; 0.6 s later the exploration probe
began on the not-yet-changed village frame, the screen became the world map and the claim paused
'exploration_screen_unverified' after 180 s.
15:49 칸다소바: the Cairos list showed the one-time '[심연의 층] 난이도가 열렸습니다' notice -> unknown_screen_persisted.
"""
import time
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Observation, Recognizer
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ('account1', 'account2', 'account3')


class Base(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.account['exploration'] = {'target': 'chaos5', 'recharge_enabled': True}
        self.c = self.w.exploration_cycle
        self.w.store.flag(self.w.id, 'exploration_probe_at', 0)

    def home(self):
        return Observation('dungeon_home', {'menu': 'basic', 'facility_button': [588, 362]}, {})


class ProbeAfterOwnTap(Base):
    def test_no_probe_while_a_tap_transition_is_in_flight(self):
        self.w.remote_ticket = {'id': 'initial-a1', 'action': 'dungeon:death', 'initial': True,
                                'phase': 'requested', 'expires': 1e12}
        self.assertTrue(self.c.idle_probe_due(self.home(), True, True))      # gap before the first tap
        self.w.expected = {'sold', 'running', 'dungeon_world', 'finished'}    # open_repeat was tapped
        self.assertFalse(self.c.idle_probe_due(self.home(), True, True))


class ClaimGivesWayToDungeonEntry(Base):
    def claim(self):
        self.c.begin(); self.c.task['probe'] = True; self.c.save()

    def test_unstarted_claim_releases_world_map_and_list(self):
        for state in ('dungeon_world', 'dungeon_list', 'dungeon_map'):
            self.claim()
            self.w.remote_ticket = {'id': 'initial-a1', 'action': 'dungeon:death', 'initial': True,
                                    'phase': 'requested', 'expires': 1e12, 'callback': lambda *a: None}
            o = Observation(state, {'raid_available': True} if state == 'dungeon_world' else {}, {})
            self.assertTrue(self.c.release_for_dungeon_entry(o), state)
            self.assertFalse(self.c.active, state)
            self.assertGreater(self.c.task.get('retry_after', 0), time.time() + 500, state)

    def test_never_releases_an_issued_purchase_or_start(self):
        for key in ('start_sent', 'purchase_sent', 'operation'):
            self.claim(); self.c.task[key] = True
            self.w.remote_ticket = {'id': 'initial-a1', 'action': 'dungeon:death', 'initial': True,
                                    'phase': 'requested', 'expires': 1e12}
            self.assertFalse(self.c.release_for_dungeon_entry(Observation('dungeon_world', {}, {})), key)
            self.assertTrue(self.c.active, key)

    def test_no_dungeon_ticket_keeps_the_claim(self):
        self.claim(); self.w.remote_ticket = None
        self.assertFalse(self.c.release_for_dungeon_entry(Observation('dungeon_world', {}, {})))
        self.assertTrue(self.c.active)

    def test_tick_on_world_map_never_pauses(self):
        self.claim()
        self.w.remote_ticket = {'id': 'initial-a1', 'action': 'dungeon:death', 'initial': True,
                                'phase': 'requested', 'expires': 1e12, 'callback': lambda *a: None}
        self.c.task['unknown_since'] = time.time() - 400; self.c.save()
        self.c.tick(Observation('dungeon_world', {'raid_available': True}, {}), 10)
        self.assertFalse(self.w.paused.is_set())
        self.assertFalse(self.c.active)


class AbyssUnlockNotice(unittest.TestCase):
    def test_notice_is_closed_with_confirm_for_every_profile(self):
        im = Image.open(ROOT / 'tests/data/abyss-notice-20261213/notice-1000.png').convert('RGB')
        for a in PROFILES:
            o = Recognizer(ROOT / f'profiles/{a}.json').recognize(im)
            self.assertEqual((o.state, o.facts.get('overlay')), ('dungeon_promotion', 'abyss_unlock_notice'), a)
            self.assertTrue(o.facts.get('close_verified'), a)
            x, y = o.facts['close_xy']
            self.assertTrue(440 <= x <= 560 and 400 <= y <= 440, a)              # the '확인' button

    def test_village_is_not_the_notice(self):
        im = Image.open(ROOT / 'tests/data/hunik-village-20261213/village-1000.png').convert('RGB')
        o = Recognizer(ROOT / 'profiles/account3.json').recognize(im)
        self.assertNotEqual(o.facts.get('overlay'), 'abyss_unlock_notice')


if __name__ == '__main__':
    unittest.main()
