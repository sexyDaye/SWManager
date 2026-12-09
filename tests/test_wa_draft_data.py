"""2026-11-09: picks, bans and leaders use observed Guardian statistics and our own record."""
import unittest
from pathlib import Path
from swmanager.skill_catalog import SkillPlanner
from rta_local.policy import DraftPolicy
from rta_local.meta_stats import MetaStats

ROOT = Path(__file__).resolve().parents[1]


def summary(win=.5, pick=.05, lead=0.0, picks=50000):
    return {'win_rate': win, 'pick_rate': pick, 'ban_rate': .1, 'lead_rate': lead, 'picks': picks}


class MetaStatsTests(unittest.TestCase):
    def setUp(self):
        self.s = MetaStats(meta={'summary': {'A': summary(.52, .30), 'B': summary(.50, .002)},
                                 'against': {'A': {'E': [20000, .56]}, 'C': {'E': [50, .80]}},
                                 'with': {'A': {'P': [20000, .55]}}},
                           own={'accounts': {'acc': {'monsters': {'A': [40, 10], 'B': [40, 20]},
                                                     'leaders': {'A': [10, 2]}}}})

    def test_matchup_is_shrunk_by_sample_size(self):
        self.assertAlmostEqual(self.s.vs('A', 'E'), .06 * 20000 / 21500, places=4)
        self.assertLess(abs(self.s.vs('C', 'E')), .01)          # 50 games barely count
        self.assertAlmostEqual(self.s.vs('E', 'A'), -self.s.vs('A', 'E'))  # mirror

    def test_popularity_rewards_guardian_picks_and_penalizes_unseen(self):
        self.assertGreater(self.s.popularity('A'), 0)
        self.assertEqual(self.s.popularity('B'), -MetaStats.POPULARITY_SPAN)
        self.assertEqual(self.s.popularity('missing'), -MetaStats.POPULARITY_SPAN)

    def test_own_record_is_relative_to_account_average(self):
        # Account average 30/80 = 37.5%: A (25%) is below it, B (50%) above.
        # User 2026-11-25: only the outcome account's (옥절) results count; other accounts share them.
        from unittest import mock
        with mock.patch('rta_local.weights.outcome_accounts', return_value=('acc',)):
            self.assertLess(self.s.own_delta('acc', 'A'), 0)
            self.assertGreater(self.s.own_delta('acc', 'B'), 0)
            self.assertEqual(self.s.own_delta('other', 'A'), self.s.own_delta('acc', 'A'))
        with mock.patch('rta_local.weights.outcome_accounts', return_value=('nobody',)):
            self.assertEqual(self.s.own_delta('acc', 'A'), 0)

    def test_empty_data_is_neutral(self):
        empty = MetaStats(meta={}, own={})
        self.assertEqual(empty.pick_delta('A', ('P',), ('E',)), 0)
        self.assertEqual(empty.popularity('A'), 0)


class DraftDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def draft(self, meta, own=None):
        return DraftPolicy(self.planner, stats=MetaStats(meta=meta, own=own or {}))

    def test_counter_matchup_moves_a_monster_up(self):
        pool = ['19215', '16615', '28915']                      # Veromos, Ragdoll, Gapsoo
        flat = {'summary': {i: summary() for i in pool}}
        base = self.draft(flat).pick_order(pool, [], 'account1', ['35913'], 1)
        boosted = dict(flat, against={base[-1]: {'35913': [30000, .60]}})
        self.assertEqual(self.draft(boosted).pick_order(pool, [], 'account1', ['35913'], 1)[0], base[-1])

    def test_leader_follows_guardian_lead_rate_and_own_record(self):
        team = ['35915', '28915', '15712', '16611']             # Dark Stark, Gapsoo, Juno, Chow
        meta = {'summary': {'35915': summary(lead=.57), '28915': summary(lead=.14),
                            '15712': summary(lead=.02), '16611': summary(lead=.04)}}
        self.assertEqual(self.draft(meta).leader(team, {}, set(team), 'account1'), '35915')
        bad = {'accounts': {'account1': {'leaders': {'35915': [40, 2], '28915': [40, 30]}}}}
        # 2026-11-20 user rule: an Attack Speed lead (Dark Stark) stays first; records no longer override it.
        self.assertEqual(self.draft(meta, bad).leader(team, {}, set(team), 'account1'), '35915')

    def test_ban_prefers_the_monster_our_team_loses_to(self):
        slots = [f'opponent:{i}' for i in range(5)]
        ids = dict(zip(slots, ['16811', '23711', '18611', '21811', '15713']))
        own = ['13812', '13811', '28915', '20714', '35913']
        base = self.draft({'summary': {}}).ban(slots, ids, own, 'account2')
        target = next(s for s in slots if s != base)
        against = {o: {ids[target]: [40000, .40]} for o in own}
        self.assertEqual(self.draft({'summary': {}, 'against': against}).ban(slots, ids, own, 'account2'), target)


if __name__ == '__main__':
    unittest.main()
