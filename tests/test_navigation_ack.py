"""Stored village frames must not permit endless unacknowledged input."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image
from tests import test_safety
from swmanager.vision import Recognizer, Observation

ROOT = Path(__file__).resolve().parents[1]


class NavigationAcknowledgment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        recognizer = Recognizer(ROOT / 'profiles/account2.json')
        cls.home = Image.open(ROOT / 'qa-native/arena-settlement-20261020/idle-home.png').convert('RGB')
        cls.menu = Image.open(ROOT / 'profiles/templates/dungeon/village_menu_actual.png').convert('RGB')
        cls.home_observation = recognizer.recognize(cls.home)
        cls.menu_observation = recognizer.recognize(cls.menu)
        # Since 2026-11-09 home red energy is read in one frame (224 here), which
        # would rightly hand home to dimension auto. This test is about input ACK.
        for o in (cls.home_observation, cls.menu_observation):
            o.facts.pop('red_energy', None)
        assert cls.home_observation.state == cls.menu_observation.state == 'dungeon_home'
        assert cls.home_observation.facts['menu'] == 'basic'
        assert cls.menu_observation.facts['menu'] == 'repeat'

    def setUp(self):
        f = self.fixture = test_safety.SafetyTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.w = f.w
        self.w.rec.profile['size'] = [1000, 562]
        self.w.rec.profile['auto_scale_resolution'] = True
        self.w.rec.profile['actions'].update(select_battle_facility=[582, 407], open_repeat=[500, 510])
        self.w.rec.navigation = SimpleNamespace(specs={'registered': True})
        self.w.remote_ticket = {'id': 'test', 'action': 'dungeon:dragon', 'initial': True,
            'phase': 'requested', 'expires': 99999, 'callback': lambda *args: None}
        f.rec.observation = self.home_observation
        f.adb.capture = lambda: self.home

    def stable_tick(self, now):
        self.w.tick(now)
        self.w.tick(now + .1)

    def test_frozen_stored_village_stops_before_fourth_input(self):
        for now in (0, 2, 4, 6):
            self.stable_tick(now)
        self.assertEqual(len(self.fixture.adb.taps), 3)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.w.reason, 'navigation_input_unacknowledged')
        self.assertFalse(self.w.store.unresolved(self.w.id))

    def test_actual_stored_menu_transition_acknowledges_input(self):
        for now in (0, 2, 4):
            self.stable_tick(now)
        self.fixture.rec.observation = self.menu_observation
        self.fixture.adb.capture = lambda: self.menu
        self.stable_tick(6)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.w.last_action, 'open_repeat')
        self.assertEqual(len(self.fixture.adb.taps), 4)

    def test_optional_wing_or_countdown_changes_do_not_acknowledge_menu(self):
        for index, now in enumerate((0, 2, 4, 6)):
            facts = dict(self.home_observation.facts, wings=index)
            self.fixture.rec.observation = Observation('dungeon_home', facts, {})
            self.stable_tick(now)
        self.assertEqual(len(self.fixture.adb.taps), 3)
        self.assertEqual(self.w.reason, 'navigation_input_unacknowledged')

    def test_explicit_resume_and_new_request_allow_new_observation_budget(self):
        request = dict(self.w.remote_ticket)
        for now in (0, 2, 4, 6):
            self.stable_tick(now)
        self.w.resume()
        self.w.remote_ticket = request
        self.stable_tick(8)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(len(self.fixture.adb.taps), 4)

    def test_transient_unknown_frame_does_not_erase_unacknowledged_inputs(self):
        for now in (0, 2, 4):
            self.stable_tick(now)
        self.fixture.rec.observation = Observation('unknown', {}, {})
        self.w.tick(5)
        self.fixture.rec.observation = self.home_observation
        self.stable_tick(6)
        self.assertEqual(len(self.fixture.adb.taps), 3)
        self.assertEqual(self.w.reason, 'navigation_input_unacknowledged')


if __name__ == '__main__':
    unittest.main()
