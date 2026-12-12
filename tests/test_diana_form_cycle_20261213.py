"""2026-12-13 다에 (user: "풍유니는 인간폼해서 2스쓰고 게이지나 폭주가터지면 다시 동물폼으로가서 평타치고 2스쿨돌면
인간형으로가서 스킬쓰고 반복이야"). Design 24, 2026-12-13 section. Every account.

Wind Unicorn 다이아나: beast 21513 (1702 basic, 1707 shield, 1677 transform), human 21613 (1682 basic,
1687 Inevitable Wound, 1697 back to beast). Cycle: transform -> skill 2 -> (extra turn) back to beast -> basic ->
when the human skill 2 has cooled down (Diana's 3rd turn after it) transform again."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
Q = ROOT / 'qa-native/skill-glow-form-20261207'
ACCOUNTS = ('account1', 'account2', 'account3')


def real_frame(name, stage):
    frame = dict(json.loads((Q / name).read_text(encoding='utf8'))['frame'])
    frame['ready_skills'] = {int(k): v for k, v in frame['ready_skills'].items()}
    frame['stage_id'] = 'turn:%d' % stage
    return frame


class DianaCycle(unittest.TestCase):
    def controller(self, account):
        from rta_local.policy import LocalController
        from swmanager.skill_catalog import SkillPlanner
        path = ROOT / ('profiles/rta-local-%s.json' % account)
        if not path.exists():  # account3 has no RTA profile file; the rule is the same class constant
            path = ROOT / 'profiles/rta-local-account1.json'
        p = json.loads(path.read_text(encoding='utf8'))
        planner = SkillPlanner.load(ROOT / p['catalog'])
        return LocalController(account, p['favorites'], planner=planner), planner

    def choose(self, c, planner, frame):
        from swmanager.world_arena import catalog_decision
        return catalog_decision(planner, c.apply_form_rules(frame), record=False).skill_id

    def beast(self, stage, transform=True):
        f = real_frame('diana-04ecf042-0065.json', stage)       # 1702 ready, 1707 cooling, 1677 ready
        f['ready_skills'][1677] = transform
        return f

    def test_full_cycle_every_account(self):
        for account in ACCOUNTS:
            c, planner = self.controller(account)
            steps = [
                (self.beast(11), 1677),                                    # start: transform
                (real_frame('diana-04ecf042-0070.json', 12), 1687),        # human: skill 2
                (real_frame('diana-04ecf042-0079.json', 14), 1697),        # extra turn, skill 2 cooling: back
                (self.beast(15), 1702),                                    # beast: basic, not the transform
                (self.beast(19), 1677),                                    # skill 2 cooled down: transform
                (real_frame('diana-04ecf042-0070.json', 20), 1687),        # human: skill 2 again
            ]
            for frame, want in steps:
                self.assertEqual(self.choose(c, planner, frame), want, (account, frame['stage_id']))

    def test_beast_with_shield_ready_still_basic_while_skill_2_cools(self):
        c, planner = self.controller('account1')
        self.choose(c, planner, real_frame('diana-04ecf042-0070.json', 12))
        self.choose(c, planner, real_frame('diana-04ecf042-0079.json', 14))
        f = real_frame('diana-04ecf042-0031.json', 15)                  # 1702, 1707 shield, 1677 all ready
        self.assertEqual(self.choose(c, planner, f), 1702)

    def test_replanning_the_same_turn_does_not_count_as_a_turn(self):
        c, planner = self.controller('account1')
        self.choose(c, planner, real_frame('diana-04ecf042-0070.json', 12))
        self.choose(c, planner, real_frame('diana-04ecf042-0079.json', 14))
        for _ in range(4):
            self.assertEqual(self.choose(c, planner, self.beast(15)), 1702)

    def test_new_match_starts_with_the_transform(self):
        c, planner = self.controller('account1')
        self.choose(c, planner, real_frame('diana-04ecf042-0070.json', 12))
        f = self.beast(13); f['match_id'] = 'another'
        self.assertEqual(self.choose(c, planner, f), 1677)

    def test_human_skill_2_seen_cooling_without_record_goes_back(self):
        c, planner = self.controller('account1')
        self.assertEqual(self.choose(c, planner, real_frame('diana-04ecf042-0079.json', 14)), 1697)
        self.assertEqual(self.choose(c, planner, self.beast(15)), 1702)


if __name__ == '__main__':
    unittest.main()
