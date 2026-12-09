"""Design 33 stage 4 (2026-12-01, user: "천상계가 갑수 선픽을 하던? … 상대방 보고 계산해서 픽")."""
import json
import unittest
from pathlib import Path

from swmanager.skill_catalog import SkillPlanner
from rta_local.policy import DraftPolicy, draft_names_pending
from rta_local.meta_stats import account_stats

ROOT = Path(__file__).resolve().parents[1]


class DraftDataFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = DraftPolicy(SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json'))
        cls.fav = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']

    def test_opener_follows_top_players_first_picks(self):
        first = json.loads((ROOT / 'data-reference/replay-first-pick.json').read_text(encoding='utf8'))['first_pick']
        opener = self.policy.pick_order(self.fav, [], 'account2')
        top = sorted(self.fav, key=lambda c: -(first.get(c) or [0])[0])[:6]
        self.assertIn(opener[0], top)
        # 갑수 (17 of 2,300 top first picks) and 16615 (6) were 옥절's usual openers.
        self.assertNotIn(opener[0], ('28915', '16615'))

    def test_visible_opponents_drive_the_pick_by_matchup(self):
        stats = account_stats('account2')
        own, opp = ['15713'], ('16813', '13812')
        avail = [i for i in self.fav if i not in own and i not in opp and i != '16115']   # core aside
        pick = self.policy.pick_order(avail, own, 'account2', opp)[0]
        # design 34 D1: objective = matchup vs the visible opponents + 1.5 x synergy with our picks
        by_data = sorted(avail, key=lambda i: -(sum(stats.vs(i, e) for e in opp)
                                                + 1.5 * sum(stats.synergy(i, o) for o in own)))
        self.assertLess(by_data.index(pick), 5)      # of ~32; over 418 logged states the median rank is 1

    def test_unnamed_opponent_pick_holds_our_pick(self):
        self.assertTrue(draft_names_pending({'opponent': ['opponent:0'], 'monster_ids': {}}))
        self.assertFalse(draft_names_pending({'opponent': ['opponent:0'], 'monster_ids': {'opponent:0': '15713'}}))
        self.assertFalse(draft_names_pending({'opponent': [], 'monster_ids': {}}))
        self.assertFalse(draft_names_pending({'opponent': ['opponent:0'], 'monster_ids': {}, 'tentative': ['15713']}))


if __name__ == '__main__':
    unittest.main()
