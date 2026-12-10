"""2026-12-10 19:5x 훈익 user report (design 41/24 note):
1. "불드나 공격을안함" - Laika 16612 skill 1 icon redrawn in game; live capture skill-icon-2643-*.png.
2. "물음양은 3번스킬먼저써야하는데 2번스킬먼저씀" - Shizuka 25011 skill 3 forced first.
3. "풍토템은 … 4번스킬 활성화되어도 인식을못하고 안씀" - Riley 25613 glowing totem (slot 4) read + used first.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'evidence/hunik-skills-20261210'


class HunikSkillChoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def units(self):
        from swmanager.skill_catalog import UnitState
        me = UnitState('ally:0', 0.9)
        friend = UnitState('ally:1', 0.6)
        foe = UnitState('enemy:0', 0.7)
        return me, [me, friend], [foe]

    def test_shizuka_skill_three_first(self):
        me, allies, foes = self.units()
        d = self.planner.choose('25011', me, allies, foes, {3229: True, 3075: True, 3080: True})
        self.assertEqual(d.slot, 3)
        # 20:0x "삼라만상 적 클릭도 안하고": the game waits for an enemy tap.
        self.assertEqual(d.target_id, 'enemy:0')
        d = self.planner.choose('25011', me, allies, foes, {3229: True, 3075: True, 3080: True},
                                valid_targets={3080: set(), 3229: {'enemy:0'}, 3075: {'ally:1'}})
        self.assertNotEqual(d.slot, 3)
        d = self.planner.choose('25011', me, allies, foes, {3229: True, 3075: True, 3080: False})
        self.assertNotEqual(d.slot, 3)

    def test_totem_first_when_full(self):
        me, allies, foes = self.units()
        d = self.planner.choose('25613', me, allies, foes, {3206: True, 3211: True, 3216: True, 3221: True})
        self.assertEqual(d.slot, 4)
        d = self.planner.choose('25613', me, allies, foes, {3206: True, 3211: True, 3216: True, 3221: False})
        self.assertNotEqual(d.slot, 4)

    def test_laika_basic_attack_possible(self):
        me, allies, foes = self.units()
        d = self.planner.choose('16612', me, allies, foes, {2643: True, 1092: False})
        self.assertIsNotNone(d)
        self.assertEqual(d.slot, 1)


@unittest.skipUnless(EVIDENCE.exists(), 'local evidence frames')
class HunikPanelFrames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.world_arena_screen import SkillPanel
        spec = json.loads((ROOT / 'profiles/world-arena-account3-hunik.json').read_text(encoding='utf-8'))
        planner = SkillPlanner.load(ROOT / spec['catalog'])
        cls.panel = SkillPanel(planner.catalog, ROOT / spec['skill_icons'], spec['favorites'])

    def describe(self, name):
        from PIL import Image
        return self.panel.describe(Image.open(EVIDENCE / name).convert('RGB'))

    def test_laika_skill_one_read(self):
        d = self.describe('0050.jpg')
        self.assertEqual(d['actor_com2us_id'], '16612')
        self.assertIs(d['ready_skills'].get(2643), True)

    def test_riley_glowing_totem_ready_dim_totem_not(self):
        d = self.describe('0046.jpg')
        self.assertEqual(d['actor_com2us_id'], '25613')
        self.assertIs(d['ready_skills'].get(3221), True)
        d = self.describe('0040.jpg')
        self.assertIs(d['ready_skills'].get(3221), False)


if __name__ == '__main__':
    unittest.main()
