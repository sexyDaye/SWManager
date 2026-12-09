"""Design 25 §15 (2026-11-25 user: "1~4는 바로 만들어요 … 가중치 잘 매길수있도록 기초"):
remaining turns, enemy effective HP, our buffs, strip/cleanse interactions, weights file, features,
match result label and the learner pipeline."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rta_local.power import side_scores, team_has
from rta_local.status_catalog import effects
from rta_local.weights import w
from swmanager.wa_threat_live import ThreatPublisher

ENEMY = [{'hp': .8, 'threat': 60, 'buffs': ['shield', 'immunity'], 'debuffs': [], 'status_turns': {'shield': 2}}]


class PowerV2(unittest.TestCase):
    def test_longer_status_counts_more(self):
        self.assertGreater(effects(debuffs={'silence'}, turns={'silence': 2})['threat'] * -1,
                           effects(debuffs={'silence'}, turns={'silence': 1})['threat'] * -1)

    def test_enemy_shield_raises_their_power(self):
        plain = side_scores([], [dict(ENEMY[0], buffs=[])], [], {})['theirs']
        self.assertGreater(side_scores([], ENEMY, [], {})['theirs'], plain)

    def test_our_attack_up_and_stun(self):
        base = side_scores([{'hp': .9}], [], [], {})['ours']
        self.assertGreater(side_scores([{'hp': .9, 'buffs': ['attack_up']}], [], [], {})['ours'], base)
        self.assertLess(side_scores([{'hp': .9, 'debuffs': ['stun']}], [], [], {})['ours'], base)

    def test_strip_on_our_team_discounts_enemy_buffs(self):
        self.assertTrue(team_has(['15715'], 'strip'))           # Giana 3 strips
        self.assertLess(side_scores([], ENEMY, ['15715'], {})['theirs'], side_scores([], ENEMY, [], {})['theirs'])

    def test_weights_file_values_are_used(self):
        self.assertEqual(w('threat.r0'), 0.15)
        self.assertEqual(w('no.such.key', 7), 7)


class LearningPipeline(unittest.TestCase):
    def test_snapshots_get_features_and_result_label(self):
        root = Path(tempfile.mkdtemp())
        (root / 'data-runtime').mkdir()
        p = ThreatPublisher('account2', root)
        t = [{'side': 'enemy', 'uid': 'u0', 'id': 'enemy:0', 'point': [600, 200], 'hp': .8}]
        e = [{'uid': 'u0', 'com2us_id': '25313', 'buffs': ['shield'], 'status_turns': {'shield': 2}}]
        p.update('m1', 1, '15713', t, e, [{'id': 'a0', 'hp': .9}])
        p.update('m1', 2, '15713', t, e, [{'id': 'a0', 'hp': .7}])
        p.finish('victory')
        p.finish('victory')                                     # once per match
        lines = [json.loads(l) for l in (root / 'data-runtime/wa-matchlog/m1.jsonl').read_text(encoding='utf8').splitlines()]
        self.assertEqual(lines[-1]['result'], 'victory')
        self.assertEqual(sum(1 for l in lines if 'result' in l), 1)
        self.assertIn('enemy_shield', lines[0]['features'])
        self.assertIn('power_balance', lines[0]['features'])

    def test_learner_reads_logs(self):
        import tools.fit_power_weights as fit
        root = Path(tempfile.mkdtemp())
        logs = root / 'data-runtime/wa-matchlog'
        logs.mkdir(parents=True)
        (root / 'docs/design').mkdir(parents=True)
        for i in range(8):
            win = i % 2 == 0
            snaps = [{'account': 'account2', 'features': {'power_balance': (20 if win else -20) + k, 'enemy_shield': 0 if win else 2}} for k in range(3)]
            (logs / ('m%d.jsonl' % i)).write_text('\n'.join(json.dumps(s) for s in snaps + [{'account': 'account2', 'result': 'victory' if win else 'defeat'}]),
                                                    encoding='utf-8')
        # User 2026-11-25: other accounts' results never train the weights (옥절 only).
        other = [{'account': 'account1', 'features': {'power_balance': 5}}, {'account': 'account1', 'result': 'victory'}]
        (logs / 'x1.jsonl').write_text('\n'.join(json.dumps(s) for s in other), encoding='utf-8')
        with mock.patch.object(fit, 'ROOT', root):
            report = fit.main(min_matches=50)
        self.assertTrue(any('결과가 있는 경기 8판' in r for r in report))
        self.assertTrue((root / 'docs/design/power-weights-report.md').exists())
        self.assertFalse((root / 'data-reference/power-weights.candidate.json').exists())


if __name__ == '__main__':
    unittest.main()
