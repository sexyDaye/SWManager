"""2026-12-04 (user "조합별로 왜 졌는지 …" → "지금 적용"): 옥절 left 안젤라 in the enemy team 21 times and won 3
(qa-native/okjeol-loss-20261204/REPORT.md). The ban now adds 옥절's own record against each opponent monster
(draft.own_ban x shrunk delta; design 33 변경 기록 표). Injected stats: the real files are not read or written."""
import unittest
from pathlib import Path

from swmanager.skill_catalog import SkillPlanner
from rta_local.meta_stats import MetaStats
from rta_local.policy import DraftPolicy

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / 'tools'))
import analyze_world_arena as awa


def stats(enemies, account='account2'):
    return MetaStats(meta={'summary': {}, 'against': {}, 'with': {}},
                     own={'accounts': {account: {'monsters': {}, 'leaders': {}, 'enemies': enemies, 'matches': 100}}})


class OwnBan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.ids = [i for i in DraftPolicy(cls.planner).enemy][:40]

    def test_own_stats_counts_enemies_left_after_our_ban(self):
        ms = [{'account': 'account2', 'result': 'defeat', 'own': list('abcde'), 'banned_ours': 'a', 'day': '2026-12-04',
               'opp_ids': {'opponent:0': '1', 'opponent:1': '2', 'opponent:2': '3', 'opponent:3': '4', 'opponent:4': '5'},
               'our_ban_id': '5', 'leader': 'b'},
              {'account': 'account2', 'result': 'victory', 'own': list('abcde'), 'banned_ours': 'b', 'day': '2026-12-04',
               'opp_ids': {'opponent:0': '1', 'opponent:1': '6'}, 'our_ban_id': '1', 'leader': 'c'}]
        e = awa.own_stats(ms)['account2']['enemies']
        self.assertEqual(e['1'], [1, 0])        # banned in the win -> only the loss counts
        self.assertNotIn('5', e)                 # banned in the loss
        self.assertEqual(e['6'], [1, 1])

    def test_enemy_we_lose_to_gets_banned(self):
        opp = ['opponent:%d' % i for i in range(5)]
        ident = dict(zip(opp, self.ids[:5]))
        own = self.ids[10:15]
        base = DraftPolicy(self.planner, stats=stats({})).ban_scores(opp, ident, own, 'account2')
        order = sorted(base, key=base.get, reverse=True)
        target = order[1]                                  # the runner-up of the neutral ban
        record = {ident[s]: [40, 20] for s in opp}
        record[ident[target]] = [40, 0]                    # we never win while it stays
        p = DraftPolicy(self.planner, stats=stats(record))
        bonus = p.own_ban_value(ident[target], 'account2')
        after = p.ban_scores(opp, ident, own, 'account2')
        self.assertAlmostEqual(after[target] - base[target], bonus, places=6)
        self.assertGreater(bonus, 0)
        if bonus > base[order[0]] - base[target] - p.own_ban_value(ident[order[0]], 'account2'):
            self.assertEqual(p.ban(opp, ident, own, 'account2'), target)
        slot = next(s for s in p.explain_ban(opp, ident, own, 'account2')['slots'] if s['slot'] == target)
        self.assertAlmostEqual(slot['own_ban'], round(bonus, 2))

    def test_ban_is_the_max_of_ban_scores(self):
        opp = ['opponent:%d' % i for i in range(5)]
        ident = dict(zip(opp, self.ids[5:10]))
        p = DraftPolicy(self.planner, stats=stats({}))
        sc = p.ban_scores(opp, ident, self.ids[20:25], 'account2')
        self.assertEqual(p.ban(opp, ident, self.ids[20:25], 'account2'), max(sc, key=sc.get))

    def test_no_record_or_no_account_changes_nothing(self):
        p = DraftPolicy(self.planner, stats=stats({}))
        self.assertEqual(p.own_ban_value(self.ids[0], 'account2'), 0.0)
        self.assertEqual(p.own_ban_value(self.ids[0], None), 0.0)

    def test_only_okjeol_outcomes_count(self):
        # 다에 asks -> 옥절's record is used (user 2026-11-25); 다에's own results are never read.
        s = MetaStats(meta={'summary': {}, 'against': {}, 'with': {}},
                      own={'accounts': {'account1': {'enemies': {'x': [20, 0]}},
                                        'account2': {'enemies': {'x': [20, 10], 'y': [20, 10]}}}})
        self.assertAlmostEqual(s.own_enemy_delta('account1', 'x'), 0.0)


if __name__ == '__main__':
    unittest.main()
