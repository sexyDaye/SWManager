"""2026-11-21 11:17 account3: Karuel and Lanoah skill 1 ('ally target's Attack Bar', catalog
target 'self'), green arrows over all four allies, no parsed allies/enemies -> no decision,
no input for 9.5 s, turn timed out. After a 1.5 s grace the highlighted skill is aimed."""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swmanager.skill_catalog import SkillPlanner
from rta_challenge.runtime import Planner, green_ally

FRAME = json.loads((Path(__file__).parent / 'fixtures/turn-20261121/karuel-ally-skill1-undecided.json').read_text(encoding='utf8'))['frame']
PLANNER = SkillPlanner.load('data-reference/swarfarm/catalog.json')


def planner():
    reader = SimpleNamespace(controller=SimpleNamespace(data={}, planner=PLANNER))
    p = Planner(reader, SimpleNamespace(data={}, save=Mock()))
    p.draft = Mock(); p.draft.last = {}
    return p


class UndecidedTurn(unittest.TestCase):
    def test_waits_the_grace_then_aims_at_an_arrowed_ally(self):
        p = planner()
        with patch('rta_challenge.runtime.time.time', return_value=1000.0):
            self.assertIsNone(p.choose(FRAME))
        with patch('rta_challenge.runtime.time.time', return_value=1001.0):
            self.assertIsNone(p.choose(FRAME))                 # still inside the grace
        with patch('rta_challenge.runtime.time.time', return_value=1001.6):
            kind, target = p.choose(FRAME)
        self.assertEqual(kind, 'target')
        self.assertTrue(target.startswith('ally:'))
        with patch('rta_challenge.runtime.time.time', return_value=1003.0):
            self.assertIsNone(p.choose(FRAME))                 # sent once per turn

    def test_self_skill_with_several_arrowed_allies_is_aimed(self):
        controls = FRAME['controls']['target']
        self.assertIsNotNone(green_ally(FRAME, None, controls, 'self'))
        self.assertIsNone(green_ally(FRAME, [], controls, 'self'))                     # masks say: nothing aimable
        self.assertEqual(green_ally(FRAME, ['ally:2'], controls, 'self'), 'ally:2')   # single legal stays


if __name__ == '__main__':
    unittest.main()
