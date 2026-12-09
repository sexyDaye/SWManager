"""Replay the captured Nov 1 failure; no game/window/input access."""
import json
import time
import unittest
from pathlib import Path

from PIL import Image

from swmanager.skill_catalog import SkillPlanner
from swmanager.vision import Recognizer
from swmanager.world_arena import Action, Controller
from swmanager.world_arena_adapter import OWN, WorldScreenAdapter
from swmanager.world_arena_live import WorldVision
from swmanager.world_arena_runtime import LocalRunner
from swmanager.world_arena_screen import normalized


ROOT = Path(__file__).resolve().parents[1]
CAPTURES = ROOT / 'qa-native/world-arena-20261103'


class FailedMatchReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = json.loads((ROOT / 'profiles/world-arena-account1.json').read_text(encoding='utf8'))
        cls.planner = SkillPlanner.load(ROOT / cls.profile['catalog'])
        cls.rec = Recognizer(ROOT / 'profiles/account1.json')

    def adapter(self):
        c = Controller('account1', self.profile['favorites'], planner=self.planner)
        c.budget.reserve('replay', 30)
        a = WorldScreenAdapter('account1', c, WorldVision(ROOT / 'profiles', self.rec.energy_bank),
                               self.profile, ROOT)
        return a, c

    def test_captured_selected_wind_knight_acknowledges_leo_and_allows_next_pick(self):
        a, c = self.adapter()
        self.assertIn('16613', a.favorites)
        self.assertNotIn('16612', a.favorites)
        a.committed = ['21513', '16615', '28613']
        a.last_opponent = tuple('opponent:' + str(i) for i in range(1, 5))
        image = Image.open(CAPTURES / 'selected-leo.png')
        f = a.describe(image, time.monotonic())
        self.assertTrue(f['verified'])
        self.assertEqual(f['tentative'], ['16613'])
        self.assertTrue(LocalRunner.accepted(Action('pick', '16613', 'selected'), f, LocalRunner.key(f)))
        action = c.plan(f, time.monotonic())
        self.assertEqual(action.kind, 'pick')
        self.assertNotIn(action.value, f['own'] + f['tentative'])

    def test_same_family_dark_and_wind_are_distinct_even_in_dimmed_roster(self):
        a, _ = self.adapter()
        for name in ('selected-leo.png', 'dimmed-draft.jpg'):
            im = normalized(Image.open(CAPTURES / name))
            found = {r['index']: r['id'] for r in a.roster(im, OWN)}
            self.assertEqual(found[1], '16615')  # Dark Ragdoll.
            self.assertEqual(found[2], '16613')  # Wind Leo, not fire Laika.
        x, y, xx, yy = OWN[2]
        self.assertIsNone(a.identity(im[y:yy, x:xx], ['16611', '16615'])[0])

    def test_captured_leo_turn_is_actionable_but_passive_is_not_ready(self):
        a, _ = self.adapter()
        a.combat = True
        f = a.describe(Image.open(CAPTURES / 'leo-turn.jpg'), time.monotonic())
        self.assertTrue(f['verified'])
        self.assertEqual(f['stage'], 'turn')
        self.assertEqual(f['actor_com2us_id'], '16613')
        self.assertTrue(f['ready_skills'][1086])
        self.assertFalse(f['ready_skills'][1096])

    def test_server_auto_selected_unknown_fifth_monster_stays_unverified(self):
        a, _ = self.adapter()
        a.combat = True
        f = a.describe(Image.open(CAPTURES / 'unknown-autopick-turn.jpg'), time.monotonic())
        self.assertFalse(f['verified'])
        self.assertEqual(f['stage'], 'turn_pending')
        self.assertEqual(f['controls'], {})


if __name__ == '__main__':
    unittest.main()
