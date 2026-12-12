"""2026-12-07 11:0x-11:2x 옥절 (user: "풍드나 2스 스킬쿨 돌았는데도 두번이나 안썼어요" / "풍유니도 픽해놓고 인간폼 2스쓰는게
포인트인데 쉴드걸고있네"). Design 24, 2026-12-07 section.

1. Glowing skill icons (Leo/Ragdoll/Lamiella skill 2) matched .82-.85 (< .88) and the slot vanished from ready_skills.
2. 다이아나: beast form takes the transform whenever ready; the human form never switches back.
3. "물드루 스킬도 안쓰고 뭐하니": Abellio S3 'Wild Cure' (all-ally heal) was an enemy-target skill -> six enemy taps.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
Q = ROOT / 'qa-native/skill-glow-form-20261207'


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        p = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        cls.profile = p
        cls.planner = SkillPlanner.load(ROOT / p['catalog'])


class GlowingSkillSlot(Base):
    def describe(self, name, ids):
        from PIL import Image
        from swmanager.world_arena_screen import SkillPanel
        panel = SkillPanel(self.planner.catalog, ROOT / self.profile['skill_icons'], self.profile['favorites'])
        panel.monster_ids = ids
        return panel.describe(Image.open(Q / name).convert('RGB'))

    def test_leo_glowing_skill_2_is_ready(self):
        ids = ['15713', '16613', '16615', '22211', '21811']
        for name in ('25cab683-0107.jpg', '25cab683-0110.jpg', 'a8ffb50a-0054.jpg'):
            r = self.describe(name, ids)
            self.assertEqual(r['actor_com2us_id'], '16613', name)
            self.assertIs(r['ready_skills'].get(1090), True, name)

    def test_leo_skill_2_on_cooldown_stays_not_ready(self):
        r = self.describe('25cab683-0097.jpg', ['15713', '16613', '16615', '22211', '21811'])
        self.assertIs(r['ready_skills'].get(1090), False)

    def test_ragdoll_glowing_skill_2_is_ready(self):
        r = self.describe('af5da10c-0075.jpg', ['16615', '16613', '15712', '28915', '35913'])
        self.assertEqual(r['actor_com2us_id'], '16615')
        self.assertIs(r['ready_skills'].get(1091), True)


class DianaForm(Base):
    def decide(self, name):
        from rta_local.policy import LocalController
        from swmanager.world_arena import catalog_decision
        c = LocalController('account2', self.profile['favorites'], planner=self.planner)
        frame = dict(json.loads((Q / name).read_text(encoding='utf8'))['frame'])
        frame['valid_skill_targets'] = None
        frame['ready_skills'] = {int(k): v for k, v in frame['ready_skills'].items()}
        ruled = c.apply_form_rules(frame)
        return ruled, catalog_decision(self.planner, ruled, record=False)

    def test_beast_form_transforms_before_shield_or_basic(self):
        for name in ('diana-04ecf042-0031.json', 'diana-04ecf042-0044.json', 'diana-04ecf042-0065.json'):
            _, d = self.decide(name)
            self.assertEqual(d.skill_id, 1677, name)

    def test_human_form_uses_skill_2(self):
        _, d = self.decide('diana-04ecf042-0070.json')
        self.assertEqual(d.skill_id, 1687)

    def test_human_form_switches_back_while_skill_2_cools(self):
        # 2026-12-13 user rule replaced 'never switch back' (tests/test_diana_form_cycle_20261213.py).
        _, d = self.decide('diana-04ecf042-0079.json')
        self.assertEqual(d.skill_id, 1697)

    def test_other_monsters_unchanged(self):
        from rta_local.policy import LocalController
        c = LocalController('account2', self.profile['favorites'], planner=self.planner)
        frame = {'actor_com2us_id': '16613', 'ready_skills': {1086: True, 1090: True}}
        self.assertIs(c.apply_form_rules(frame), frame)


class DruidAllySkills(Base):
    def test_druid_skill_3_ally_targets_match_the_other_stance(self):
        for bad, good in ((2011, 2021), (2025, 2015), (2023, 2013)):
            self.assertEqual(self.planner.skills[str(bad)]['target'], self.planner.skills[str(good)]['target'], bad)

    def test_abellio_wild_cure_is_cast_on_allies(self):
        from swmanager.world_arena import catalog_decision
        frame = dict(json.loads((Q / 'abellio-331be4-0040.json').read_text(encoding='utf8'))['frame'])
        frame['valid_skill_targets'] = None
        frame['ready_skills'] = {int(k): v for k, v in frame['ready_skills'].items()}
        d = catalog_decision(self.planner, frame, record=False)
        self.assertEqual(d.skill_id, 2011)
        self.assertFalse(str(d.target_id or '').startswith('enemy'))


if __name__ == '__main__':
    unittest.main()
