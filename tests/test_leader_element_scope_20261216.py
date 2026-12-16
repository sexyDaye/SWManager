"""2026-12-16 (design 33, 12-16 section): an element-only lead that covers fewer than 3 of the fielded four ranks below
every team-wide lead. 옥절 led with 갑수 (Dark-only HP +50%) over 조세핀 (accuracy, all) / 퓨어바닐라 (resistance, all) and
won 16/44 with such narrow leads vs 53% otherwise. Pure rule tests: no runtime file is read or written."""
import unittest
from pathlib import Path

from swmanager.skill_catalog import SkillPlanner, leader_value, best_leader
from rta_local.policy import DraftPolicy

ROOT = Path(__file__).resolve().parents[1]
GAPSOO, JOSEPHINE, VANILLA, WOOSA, SEARA, VELAJUEL = '28915', '21811', '26313', '18611', '15713', '17012'
DARK_NO_LEAD = ('15105', '12705')       # Devilmon, Ghost: Dark, no arena lead


class LeaderElementScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.m = cls.planner.monsters
        cls.draft = DraftPolicy(cls.planner)

    def lead(self, team):
        return self.draft.leader(list(team), {}, set(team), 'account2')

    def test_narrow_dark_hp_lead_loses_to_team_wide_leads(self):
        team = [GAPSOO, JOSEPHINE, VANILLA, WOOSA]           # 갑수 alone is Dark
        self.assertNotEqual(self.lead(team), GAPSOO)
        self.assertEqual(self.lead(team), VANILLA)             # resistance 55 > accuracy 41 (same tier, larger amount)
        self.assertEqual(leader_value(self.m[GAPSOO], [self.m[i] for i in team])[0], 0)

    def test_narrow_fire_hp_lead_also_drops(self):
        team = [VELAJUEL, JOSEPHINE, GAPSOO, WOOSA]
        self.assertIn(self.lead(team), {JOSEPHINE, WOOSA})

    def test_element_lead_covering_three_keeps_its_hp_tier(self):
        team = [GAPSOO, *DARK_NO_LEAD, JOSEPHINE]              # three Dark: 갑수 lead covers 3 of 4
        self.assertEqual(self.lead(team), GAPSOO)

    def test_speed_lead_still_first_and_narrow_lead_used_when_alone(self):
        self.assertEqual(self.lead([SEARA, GAPSOO, JOSEPHINE, VANILLA]), SEARA)
        alone = [GAPSOO, *DARK_NO_LEAD[:1], '13005']           # no other usable lead: the narrow one still leads
        self.assertEqual(best_leader(self.m, alone), GAPSOO)


if __name__ == '__main__':
    unittest.main()
