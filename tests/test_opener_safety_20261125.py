"""2026-11-25: account2 opened every first pick with Vanessa (11-24: 2/13). The opener now weighs
how the 30 most picked monsters counter it, and the speed-lead bonus waits for a 3+ team."""
import json
import unittest
from pathlib import Path

from rta_local.meta_stats import account_stats
from rta_local.policy import DraftPolicy
from swmanager.skill_catalog import SkillPlanner

ROOT = Path(__file__).resolve().parents[1]


class OpenerSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text('utf8'))
        cls.policy = DraftPolicy(SkillPlanner.load(ROOT / cls.profile['catalog']))

    def test_vanessa_is_the_least_safe_opener_in_data(self):
        st = account_stats('account2')
        self.assertLess(st.opener_safety('13812'), st.opener_safety('28915'))

    def test_opener_is_not_the_speed_leader_by_default(self):
        ranking = self.policy._rank_picks(tuple(self.profile['favorites']), (), 'account2', (), 1)
        self.assertNotEqual(ranking[0], '13812')
        self.assertGreater(account_stats('account2').opener_safety(ranking[0]), 0)


if __name__ == '__main__':
    unittest.main()
