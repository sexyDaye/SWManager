import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import test_safety as fixture
from swmanager.battle_continue import handle, pending
from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'qa-native/battle-continue-20261104'


class ScoutInterruptionModalTests(unittest.TestCase):
    def test_native_checkbox_states_and_confirmation_use_battle_route(self):
        cases = fixture.SafetyTests()
        cases.setUp()
        self.addCleanup(cases.doCleanups)
        worker = cases.w
        recognizer = Recognizer(ROOT / 'profiles/account1.json')
        worker.rec = recognizer
        unchecked = Image.open(EVIDENCE / 'unchecked.png').convert('RGB')
        checked = Image.open(EVIDENCE / 'checked.png').convert('RGB')
        def replay(image, expected_state, now):
            cases.adb.capture = lambda: image
            worker.streak = 2
            observation = recognizer.recognize(image)
            self.assertEqual(observation.state, 'battle_continue_confirm')
            self.assertEqual(observation.facts['remember_state'], expected_state)
            self.assertTrue(handle(worker, observation, now))

        with patch.object(recognizer, 'validate_live'):
            replay(unchecked, 'unchecked', 20)
            self.assertEqual(worker.last_action, 'check_battle_continue_today')
            self.assertFalse(pending(worker))
            replay(unchecked, 'unchecked', 24)
            self.assertEqual(len(cases.adb.taps), 1)
            replay(checked, 'checked', 28)
            self.assertEqual(worker.last_action, 'confirm_start')
            self.assertTrue(pending(worker))
            replay(checked, 'checked', 32)
        self.assertEqual(len(cases.adb.taps), 2)
        self.assertFalse(cases.store.unresolved(worker.id))
