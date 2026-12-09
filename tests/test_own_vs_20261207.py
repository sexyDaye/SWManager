"""2026-12-07 (user "응 넣어"): 옥절's own record of our monster x against opponent monster e (own_vs)."""
import unittest

from rta_local.meta_stats import MetaStats


def stats_with(own):
    s = MetaStats.__new__(MetaStats)
    s.own = own
    return s


class OwnVsDelta(unittest.TestCase):
    def setUp(self):
        # account2: mean 62.5%; x=1 20/40 (own_delta -5/70), x=2 30/40 (own_delta +5/70)
        self.s = stats_with({'account2': {
            'monsters': {'1': [40, 20], '2': [40, 30]},
            'vs': {'1|9': [15, 2], '1|8': [15, 13], '2|9': [1, 1]}}})
        self.s.outcome_account = lambda account: 'account2'

    def test_losing_pair_is_negative_and_capped(self):
        self.assertAlmostEqual(self.s.own_vs_delta('account2', '1', '9'), -.02)

    def test_winning_pair_is_positive_and_capped(self):
        self.assertAlmostEqual(self.s.own_vs_delta('account2', '1', '8'), .02)

    def test_one_game_is_shrunk(self):
        self.assertAlmostEqual(self.s.own_vs_delta('account2', '2', '9'), (1 - (.625 + 5 / 70)) / 21)

    def test_other_accounts_read_okjeol(self):
        self.assertAlmostEqual(self.s.own_vs_delta('account1', '1', '9'), -.02)

    def test_unknown_pair_is_zero(self):
        self.assertEqual(self.s.own_vs_delta('account2', '1', '7'), 0.0)


class OwnStatsVs(unittest.TestCase):
    def test_pairs_skip_banned_on_both_sides(self):
        import importlib.util, pathlib
        root = pathlib.Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location('awa', root / 'tools/analyze_world_arena.py')
        tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)
        m = {'account': 'account2', 'result': 'victory', 'day': '2026-12-07', 'own': ['1', '2', '3', '4', '5'],
             'banned_ours': '5', 'leader': '1', 'opp_ids': {'a': '8', 'b': '9'}, 'our_ban_id': '9'}
        vs = tool.own_stats([m])['account2']['vs']
        self.assertEqual(sorted(vs), ['1|8', '2|8', '3|8', '4|8'])
        self.assertEqual(vs['1|8'], [1, 1])


if __name__ == '__main__':
    unittest.main()
