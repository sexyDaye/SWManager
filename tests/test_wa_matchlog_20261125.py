"""Design 25 §13 (2026-11-25 user): match log records who did what and the power balance —
e.g. Woosa gives shield + immunity -> its skill 3 is inferred (cooldown starts) and our Wind Oracle
(Seara) loses its bomb skills -> our power drops."""
import json
import tempfile
import unittest
from pathlib import Path

from swmanager.wa_threat_live import ThreatPublisher

TARGETS = [{'side': 'enemy', 'uid': 'u0', 'id': 'enemy:0', 'point': [600, 200], 'hp': .8},
           {'side': 'enemy', 'uid': 'u1', 'id': 'enemy:1', 'point': [750, 230], 'hp': .9}]


class MatchLog(unittest.TestCase):
    def test_woosa_immunity_inferred_and_oracle_power_drop(self):
        root = Path(tempfile.mkdtemp())
        (root / 'data-runtime').mkdir()
        p = ThreatPublisher('account2', root)
        plain = [{'uid': 'u0', 'com2us_id': '18611', 'buffs': []}, {'uid': 'u1', 'com2us_id': '25313', 'buffs': []}]
        guarded = [dict(e, buffs=['immunity', 'shield']) for e in plain]
        p.update('m1', 1, '15713', TARGETS, plain, [{'id': 'a0', 'hp': .9}])
        before = p.states['u0'].cd_left.copy()
        p.update('m1', 2, '15713', TARGETS, guarded, [{'id': 'a0', 'hp': .5}])
        p.flush()                     # snapshots are written when the own turn ends
        rows = [json.loads(l) for l in (root / 'data-runtime/wa-matchlog/m1.jsonl').read_text(encoding='utf8').splitlines()]
        kinds = {e['kind']: e for e in rows[-1]['events']}
        self.assertEqual(kinds['enemy_skill_inferred']['slot'], 3)          # Woosa 3: immunity + shield
        self.assertIn(3, p.states['u0'].cd_left)
        self.assertEqual(before, {})
        self.assertIn('15713', kinds['our_kit_blocked']['monsters'])         # Seara: no bomb target left
        self.assertLess(rows[-1]['power']['ours'], rows[0]['power']['ours'])
        self.assertTrue(kinds['ally_hp_loss']['big_hit'])


if __name__ == '__main__':
    unittest.main()
