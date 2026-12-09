"""Design 27: per-match review + online corrections, 옥절 only (2026-11-25)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rta_local import match_review as R


def snap(turn, enemies, events=(), balance=0.0, account='account2'):
    return {'match': 'm1', 'turn': turn, 'account': account, 'enemies': enemies,
            'power': {'balance': balance}, 'events': list(events)}


E = lambda uid, cid, threat, name: {'uid': uid, 'cid': cid, 'threat': threat, 'name_ko': name, 'hp': 1.0}


class Review(unittest.TestCase):
    def lines(self, result='defeat'):
        en = [E('a:m1:enemy:0', '111', 50, '딜러A'), E('a:m1:enemy:1', '222', 25, '서폿B'), E('a:m1:enemy:2', None, 20, None)]
        return [snap(1, en, balance=10),
                snap(2, en, [{'kind': 'enemy_skill_seen', 'uid': 'a:m1:enemy:1', 'cid': '222'},
                             {'kind': 'ally_hp_loss', 'total': .9, 'big_hit': True}], balance=-5),
                snap(3, en, [{'kind': 'enemy_skill_seen', 'uid': 'a:m1:enemy:0', 'cid': '111'},
                             {'kind': 'ally_hp_loss', 'total': .1}], balance=-20),
                {'match': 'm1', 'result': result, 'account': 'account2'}]

    def test_findings_and_shares(self):
        rv = R.review(self.lines())
        self.assertEqual(rv['damage_share'], {'222': .9, '111': .1})
        self.assertAlmostEqual(rv['threat_share']['111'], 50 / 75, places=2)
        text = ' / '.join(rv['findings'])
        self.assertIn('서폿B가 피해 90%', text)            # underestimated
        self.assertIn('딜러A 위협 몫', text)                 # overestimated
        self.assertIn('파워밸런스 역전 턴 2', text)

    def test_off_target_turns(self):
        lines = self.lines()
        lines[0]['our_action'] = {'actor': 'x', 'slot': 2, 'target_uid': 'a:m1:enemy:2'}   # hit the 20, 50 alive
        rv = R.review(lines)
        self.assertEqual(len(rv['off_target']), 1)
        self.assertIn('최고 위협이 아닌 적을 친 턴 1회', ' / '.join(rv['findings']))

    def test_apply_moves_threat_and_calibration(self):
        data = R.apply(R.review(self.lines()), {'threat_adj': {}, 'calibration': {'a': 0.0, 'b': 1.0, 'n': 0}})
        self.assertGreater(data['threat_adj']['222']['value'], 0)
        self.assertLess(data['threat_adj']['111']['value'], 0)
        self.assertLessEqual(abs(data['threat_adj']['222']['value']), R.ADJ_CAP)
        self.assertLess(data['calibration']['a'], 0)          # a defeat lowers the base win chance
        self.assertEqual(data['calibration']['n'], 1)

    def test_other_accounts_never_train(self):
        tmp = Path(tempfile.mkdtemp())
        log = tmp / 'm1.jsonl'
        log.write_text('\n'.join(json.dumps(l) for l in self.lines()), encoding='utf-8')
        # 2026-11-26 09:15: this test wrote the REAL data-runtime/WA_REVIEW_HOLD-account2 and paused 옥절. ROOT -> tmp.
        (tmp / 'data-runtime').mkdir()
        from rta_local import weights as W
        with mock.patch.object(R, 'ROOT', tmp), mock.patch.object(R, 'CORRECTIONS', tmp / 'pc.json'), mock.patch.object(R, 'write_report', lambda rv: None), \
                mock.patch.object(W, 'corrections_frozen', lambda: False):
            self.assertIsNone(R.on_match_finished(log, 'account3'))
            self.assertFalse((tmp / 'pc.json').exists())
            rv = R.on_match_finished(log, 'account2')
            self.assertIsNotNone(rv)
            saved = json.loads((tmp / 'pc.json').read_text(encoding='utf8'))
            self.assertIn('222', saved['threat_adj'])
            with mock.patch.object(R, 'CORRECTIONS', tmp / 'pc.json'):
                self.assertGreater(R.threat_adj('222'), 0)
                self.assertTrue(0 < R.win_chance(0) < 1)

    def test_frozen_reviews_but_never_learns(self):
        # Design 33 (2026-12-01): corrections frozen -> report still written, corrections file untouched.
        tmp = Path(tempfile.mkdtemp())
        log = tmp / 'm1.jsonl'
        log.write_text('\n'.join(json.dumps(l) for l in self.lines()), encoding='utf-8')
        (tmp / 'data-runtime').mkdir()
        reports = []
        from rta_local import weights as W
        with mock.patch.object(R, 'ROOT', tmp), mock.patch.object(R, 'CORRECTIONS', tmp / 'pc.json'), \
                mock.patch.object(R, 'write_report', reports.append), mock.patch.object(W, 'corrections_frozen', lambda: True):
            rv = R.on_match_finished(log, 'account2')
        self.assertTrue(rv and rv.get('frozen'))
        self.assertEqual(len(reports), 1)
        self.assertFalse((tmp / 'pc.json').exists())
        self.assertFalse(any((tmp / 'data-runtime').iterdir()))


if __name__ == '__main__':
    unittest.main()


class ReportWithDraft(unittest.TestCase):
    def test_defeat_report_has_draft_reasons_and_ledger(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'data-runtime' / 'draft-reasons').mkdir(parents=True)
        (tmp / 'data-reference').mkdir()
        (tmp / 'data-reference' / 'kill-priority.json').write_text(json.dumps({'monsters': {
            '111': {'name_ko': '딜러A'}, '222': {'name_ko': '서폿B'}, '333': {'name_ko': '우리C'}}}), encoding='utf-8')
        recs = [{'kind': 'pick', 'match_id': 'm1', 'picked': '333', 'rank': 1, 'opponents': ['111', '222'],
                 'candidates': [{'id': '333', 'answers_enemy_threats': ['debuff'], 'data_vs': {'111': 5.0}, 'individual': 20}]},
                {'kind': 'ban', 'match_id': 'm1', 'chosen_id': '111',
                 'slots': [{'id': '111', 'data_threat': 10}, {'id': '222', 'data_threat': 3}]}]
        (tmp / 'data-runtime' / 'draft-reasons' / '20261126.jsonl').write_text('\n'.join(json.dumps(r) for r in recs), encoding='utf-8')
        rv = R.review(Review().lines('defeat'))
        if hasattr(R._name, 'kp'):
            del R._name.kp
        with mock.patch.object(R, 'ROOT', tmp), mock.patch.object(R, 'CORRECTIONS', tmp / 'pc.json'):
            path = R.write_report(rv)
            text = path.read_text(encoding='utf8')
            self.assertIn('### 밴픽 근거', text)
            self.assertIn('픽 우리C (후보 1순위)', text)
            self.assertIn('밴 딜러A', text)
            self.assertIn('### 패배 원인·다음 조치', text)
            self.assertIn('서폿B가 피해 90%', text)
            self.assertTrue((tmp / 'docs' / 'okjeol' / 'losses.md').exists())
        if hasattr(R._name, 'kp'):
            del R._name.kp


class VanishedAllies(unittest.TestCase):
    def test_flickering_ally_list_counts_each_ally_once(self):
        # 2026-11-26: rows are partial and ids jitter (ally@6:6 / @6:7); only a lasting drop counts.
        A = lambda n: [{'id': 'ally@%d:6' % (i + t), 'hp': .8} for i in range(n)] if (t := 0) == 0 else []
        en = [E('a:m1:enemy:0', '111', 50, '딜러A')]
        counts = [4, 1, 4, 3, 2, 3, 3, 2, 3, 3, 3, 1]
        lines = [dict(snap(t, en), allies=A(n)) for t, n in enumerate(counts, 1)]
        lines.append({'match': 'm1', 'result': 'defeat', 'account': 'account2'})
        rv = R.review(lines)
        self.assertEqual(rv['vanished'], 1)      # 4 never seen again after turn 3; the last-turn 1 is too late


class CategoryCorrections(unittest.TestCase):
    def test_tempo_and_debuff_evidence_move_multipliers(self):
        en = [E('a:m1:enemy:0', '111', 50, '딜러A')]
        lines = [dict(snap(1, en), at=100.0),
                 dict(snap(2, en, [{'kind': 'ally_debuff_gained', 'debuffs': ['defense_break', 'stun']}] * 3), at=110.0),
                 dict(snap(3, en, [{'kind': 'ally_debuff_gained', 'debuffs': ['bomb']}]), at=150.0)]
        ev = R.category_evidence(lines)
        self.assertEqual((ev['debuffs'], ev['lockouts'], ev['tempo_gaps']), (4, 3, 1))
        data = {'threat_adj': {}}
        out = R.apply_categories({'result': 'defeat', 'damage_share': {}}, ev, ['111'], data,
                                 {'111': {'debuff', 'team_atb'}})
        self.assertEqual(data['category_mult']['debuff'], 1.15)
        self.assertEqual(data['category_mult']['team_atb'], 1.15)
        self.assertGreater(data['threat_adj']['111']['value'], 0)      # unknown caster: spread to the drafted source
        self.assertTrue(out)
        R.apply_categories({'result': 'victory', 'damage_share': {}}, ev, ['111'], data, None)
        self.assertEqual(data['category_mult']['debuff'], 1.1)          # a win eases it back toward 1.0
