"""Design 31 wa_audit: log parsing, match audit on a real 옥절 match, recognition events, suggestion math."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wa_audit import common, okjeol, recog, analyze

MATCH = '8d28a1893a464658bb675aca543422e9'      # 옥절 11-27 30th: 렉시 one-shot, reflect-shield 올리버


class Common(unittest.TestCase):
    def test_parse_line(self):
        p = common.parse_line('2026-11-27 20:41:59,596 INFO account2 world_arena action=target value=enemy:3 stage=turn')
        self.assertEqual((p[1], p[2]), ('INFO', 'account2'))
        self.assertTrue(p[3].startswith('world_arena action=target'))
        self.assertIsNone(common.parse_line('Traceback (most recent call last):'))
        self.assertIsNone(common.parse_line('2026-11-27 20:41:59,596 INFO Kakao')[2])


@unittest.skipUnless((common.MATCHLOG / (MATCH + '.jsonl')).exists(), 'real match log not present')
class OkjeolAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec = okjeol.build(MATCH)

    def test_draft_and_summary(self):
        r = self.rec
        self.assertEqual(r['summary']['result'], 'defeat')
        self.assertEqual([p['pick'] for p in r['draft']['our_picks']][0], '니키')
        self.assertEqual(r['draft']['ban']['banned'], '비바첼')
        self.assertEqual(r['draft']['leader'], '갑수')
        self.assertEqual(r['summary']['lethal']['name'], '간달프')
        self.assertGreaterEqual(r['summary']['hit_guarded'], 5)          # reflect + shield 올리버 turns 8-12

    def test_turn_judgement_and_aftermath(self):
        t8 = next(t for t in self.rec['turns'] if t['turn'] == 8)
        self.assertEqual(t8['target'], '올리버')
        self.assertIn('finish', t8['flags'])
        self.assertTrue(any(f.startswith('hit_guarded') for f in t8['flags']))
        self.assertTrue(t8['after'].get('target_no_drop'))
        self.assertTrue(okjeol.render_md(self.rec).startswith('# 2026-11-27 8d28a189 패'))


class Recognition(unittest.TestCase):
    def test_events_and_unknown_runs(self):
        lines = ['2026-11-27 16:16:31,911 WARNING account1 paused: arena_navigation_unverified',
                 '2026-11-27 16:16:32,000 WARNING account1 paused: user_pause',
                 '2026-11-27 20:41:19,124 WARNING account3 RTA guard rejected target: target_identity_changed',
                 '2026-11-27 20:41:20,124 WARNING account3 world_arena stalled=stale_frame match=x; logged only']
        lines += ['2026-11-27 20:42:%02d,000 INFO account1 observed=unknown facts={}' % i for i in range(recog.UNKNOWN_RUN)]
        entries = [(0,) + common.parse_line(l) for l in lines]
        with tempfile.TemporaryDirectory() as d, patch.object(recog, 'OUT', Path(d)):
            ev = recog.Recog(shots=False).feed(entries)
            kinds = [(e['account'], e['kind']) for e in ev]
            self.assertIn(('account1', 'paused'), kinds)
            self.assertEqual(sum(1 for k in kinds if k == ('account1', 'paused')), 1)     # user_pause is not a problem
            self.assertIn(('account3', 'guard_reject'), kinds)
            self.assertIn(('account3', 'stall'), kinds)
            self.assertIn(('account1', 'unknown_screen_run'), kinds)
            self.assertTrue((Path(d) / 'recog' / 'account1' / '2026-11-27.jsonl').exists())


class Suggestions(unittest.TestCase):
    def test_delta_is_bounded_and_needs_three_matches(self):
        enemy = {'1': {'n': 3, 'dmg': 1.5, 'thr': .6, 'thr_n': 3, 'lethal': 2},     # 50% damage vs 20% threat
                 '2': {'n': 2, 'dmg': 1.8, 'thr': .2, 'thr_n': 2, 'lethal': 2},     # too few matches
                 '3': {'n': 4, 'dmg': .2, 'thr': 1.6, 'thr_n': 4, 'lethal': 0}}     # 5% vs 40%
        with patch.object(analyze, 'current_adj', return_value={'1': {'value': 12.0}}):
            s = {x['cid']: x for x in analyze.suggestions(enemy, {})}
        self.assertNotIn('2', s)
        self.assertEqual(s['1']['suggested'], 15.0)            # 12 + 6 capped at 15
        self.assertEqual(s['3']['suggested'], -6.0)


if __name__ == '__main__':
    unittest.main()
