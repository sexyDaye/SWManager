"""2026-11-24: account2 (옥절, goal 심판자 3) drafts with the season 39 Punisher 2+3 capture."""
import unittest

from rta_local import meta_stats
from rta_local.meta_stats import MetaStats, account_stats, default_stats


class AccountMeta(unittest.TestCase):
    def test_account2_uses_punisher_capture_others_keep_guardian(self):
        p23 = account_stats('account2')
        self.assertIsNot(p23, default_stats())
        self.assertIn('rank group 103', meta_stats._load(meta_stats.ACCOUNT_META['account2'])['source'])
        self.assertGreaterEqual(len(p23.summary), 150)
        for account in ('account1', 'account3', None):
            self.assertIs(account_stats(account), default_stats())

    def test_own_results_stay_shared_after_refresh(self):
        base = default_stats()
        saved = base.own
        try:
            base.own = {'account2': {'monsters': {'16611': [10, 7]}}}
            self.assertIs(account_stats('account2').own, base.own)
        finally:
            base.own = saved

    def test_every_owned_account2_monster_has_matchups(self):
        import json
        from pathlib import Path
        owned = json.loads((Path(meta_stats.ROOT) / 'profiles/rta-local-account2.json').read_text('utf8'))['favorites']
        p23 = account_stats('account2')
        covered = [m for m in owned if p23.against.get(m)]
        # 31112/28112/33813/14512 are rarely played at Punisher 2+3 (no pair with 300+ games).
        self.assertGreaterEqual(len(covered), len(owned) - 4)

    def test_injected_stats_apply_to_every_account(self):
        from rta_local.policy import DraftPolicy

        class Planner:
            monsters = {}
            skills = {}
        injected = MetaStats(meta={'summary': {}}, own={})
        policy = DraftPolicy(Planner(), stats=injected)
        self.assertIs(policy.stats_for('account2'), injected)
        self.assertIs(DraftPolicy(Planner()).stats_for('account2'), account_stats('account2'))


if __name__ == '__main__':
    unittest.main()
