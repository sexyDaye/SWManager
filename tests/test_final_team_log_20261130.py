"""Design 27 2026-11-30 17:20: the leader stage writes one draft-reasons 'leader' record per match with our final four,
the monster the opponent banned from us and our leader (user: 상대가 밴한 우리 몬스터를 드래프트 기록에)."""
import unittest
from pathlib import Path
from unittest import mock

from rta_local import policy as P
from swmanager.skill_catalog import SkillPlanner

ROOT = Path(__file__).resolve().parents[1]
OWN = ['13812', '18611', '16813', '28915', '35913']     # 바네사 우사 손행자 갑수 + one banned


class FinalTeamLog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def setUp(self):
        self.c = P.LocalController('account2', list('abcdefghij'), planner=self.planner)
        self.c.budget.reserve('match', 30)
        self.c.prepare_policy()

    def frame(self, match='m1', banned=('35913',)):
        remaining = [i for i in OWN if i not in banned]
        return dict(account='account2', verified=True, captured_at=1.0, match_id=match, stage='leader',
                    stage_id='leader1', own_turn=True, size=(1000, 562), remaining=remaining,
                    banned_own=list(banned), leader_eligible=remaining, leader_selectable=remaining,
                    selected_leader=None, confirm_enabled=False,
                    controls={'leader': {i: [100 + 50 * n, 200] for n, i in enumerate(remaining)}})

    def records(self, frames):
        with mock.patch.object(P, 'write_draft_reason') as w:
            for f in frames:
                self.c.plan(f, 1.0)
        return [c.args[1] for c in w.call_args_list if c.args[1].get('kind') == 'leader']

    def test_one_record_per_match_with_final_four(self):
        recs = self.records([self.frame(), self.frame(), self.frame()])
        self.assertEqual(len(recs), 1)
        r = recs[0]
        self.assertEqual(r['match_id'], 'm1')
        self.assertEqual(r['banned_by_opponent'], '35913')
        self.assertEqual(sorted(r['final_own']), sorted(OWN[:4]))
        self.assertIn(r['leader'], OWN[:4])

    def test_next_match_logs_again(self):
        recs = self.records([self.frame('m1'), self.frame('m2', banned=('13812',))])
        self.assertEqual([r['banned_by_opponent'] for r in recs], ['35913', '13812'])

    def test_no_record_without_a_single_banned_mark(self):
        self.assertEqual(self.records([self.frame(banned=())]), [])


if __name__ == '__main__':
    unittest.main()
