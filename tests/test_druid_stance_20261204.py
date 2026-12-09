"""2026-12-04 23:3x (user: "방금 물드루이드 스킬다있는데 평타친거 오류아냐 ?"): Druid skills 2/3 mention the druid/beast
'transform', which flagged them special_resource_or_form and the planner never used them (옥절 Abellio 850d3387: skill 1 on
5 turns with 2 and 3 ready). docs/design/24-battle-awareness.md 12-04 druid section."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DruidStance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        f = json.loads((ROOT / 'evidence/druid-20261204/abellio-turn.json').read_text(encoding='utf8'))
        cls.frame = f.get('frame', f)

    def decide(self, ready):
        from swmanager.world_arena import catalog_decision
        return catalog_decision(self.planner, {**self.frame, 'ready_skills': ready}, record=False)

    def test_live_turn_uses_a_ready_big_skill(self):
        d = self.decide(self.frame['ready_skills'])
        self.assertIn(d.slot, (2, 3))

    def test_each_ready_druid_skill_is_usable_alone(self):
        for sid in ('2006', '2011'):
            only = {k: (v if k == sid else False) for k, v in self.frame['ready_skills'].items()}
            self.assertEqual(str(self.decide(only).skill_id), sid)

    def test_not_ready_icons_are_still_respected(self):
        ready = {k: (v if k == '1991' else False) for k, v in self.frame['ready_skills'].items()}
        self.assertEqual(self.decide(ready).slot, 1)

    def test_every_druid_element_and_stance_is_covered(self):
        from swmanager.skill_catalog import DRUID_STANCE
        for mid, p in self.planner.monsters.items():
            if p.get('name') in ('Abellio', 'Bellenus', 'Taranys', 'Valantis', 'Pater'):
                self.assertIn(mid, DRUID_STANCE)

    def test_other_resource_skills_stay_blocked(self):
        # 볼베르크 skill 3 needs its knowledge stacks: unchanged
        from swmanager.skill_catalog import DRUID_STANCE
        self.assertNotIn('22611', DRUID_STANCE)
        self.assertIn('special_resource_or_form', self.planner.skills['2092']['review'])


class ActiveFourthSkill(unittest.TestCase):
    """12-05 09:4x (user: "파르잔야처럼 변신캐릭은 지금보니까 변신을안하네"): 파르잔야 28311's 4th skill (The Sea Thunderer,
    state + extra turn) read ready on every turn but slot 4 was never a planner candidate (totems only)."""
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        f = json.loads((ROOT / 'evidence/druid-20261204/parjanya-turn.json').read_text(encoding='utf8'))
        cls.frame = f.get('frame', f)

    def decide(self, ready):
        from swmanager.world_arena import catalog_decision
        return catalog_decision(self.planner, {**self.frame, 'ready_skills': ready}, record=False)

    def test_ready_fourth_skill_is_used(self):
        self.assertEqual(self.decide(self.frame['ready_skills']).slot, 4)

    def test_cooling_fourth_skill_is_not(self):
        ready = {**self.frame['ready_skills'], '3768': False}
        self.assertEqual(self.decide(ready).slot, 1)

    def test_diana_form_switch_is_used_when_ready(self):
        # 2026-12-05 11:4x skill audit (user: "모든몬스터들 특히 변신형 … 전수조사"): the form switch (+ instant extra
        # turn) was kept out as 'target not structured' and was ready on 12 turns, used on 0. Now a self skill
        # (skill_catalog.correct_misread_skills) ranked after the form's other ready skills.
        from swmanager.skill_catalog import UnitState
        d = self.planner.choose('21513', UnitState(id='21513', hp=.9), [], [UnitState(id='enemy:0', hp=.9)],
                                {1677: True})
        self.assertEqual((d.skill_id, d.slot, d.target_id), (1677, 4, None))


if __name__ == '__main__':
    unittest.main()
