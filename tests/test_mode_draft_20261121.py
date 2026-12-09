"""2026-11-21: Challenge picks use the shared draft engine with the challenge's own data."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from swmanager.skill_catalog import SkillPlanner
from rta_challenge.swc_draft import SwcDraft, load_matches

PLANNER = SkillPlanner.load('data-reference/swarfarm/catalog.json')
RAMAEL, ANAVEL, CHANDRA, OPP = '29111', '19212', '17411', '35012'


def match(own, opp, result):
    return {'id': str(id(own)) + result, 'result': result,
            'draft': {'own': own + ['x'], 'remaining': own, 'opponent': opp + ['y']}}


class ModeDraft(unittest.TestCase):
    def history(self):
        rows = []
        for i in range(30):   # mode average ~30%: Ramael teams lose, Anavel teams win more
            rows.append(match([RAMAEL], [OPP], 'victory' if i % 7 == 0 else 'defeat'))
            rows.append(match([ANAVEL], [OPP], 'victory' if i % 2 == 0 else 'defeat'))
        return rows

    def test_results_count_against_the_mode_average_not_50(self):
        d = SwcDraft(PLANNER, self.history(), mode='challenge')
        self.assertLess(d.stats.mean, .5)
        self.assertLess(d.stats.base(RAMAEL), 0)
        self.assertGreater(d.stats.base(ANAVEL), 0)     # 50% beats a ~32% mode average

    def test_challenge_pick_prefers_the_winning_monster(self):
        d = SwcDraft(PLANNER, self.history(), mode='challenge')
        choice, top = d.pick([RAMAEL, ANAVEL], [], [], 1)
        self.assertEqual(choice, ANAVEL)

    def test_opponent_that_beats_us_raises_ban_threat(self):
        rows = [match([ANAVEL], [OPP], 'defeat') for _ in range(20)] + [match([ANAVEL], [CHANDRA], 'victory') for _ in range(20)]
        d = SwcDraft(PLANNER, rows, mode='challenge')
        self.assertGreater(d.stats.threat(OPP), d.stats.threat(CHANDRA))

    def test_modes_keep_separate_data(self):
        for m in load_matches(mode='challenge'):
            self.assertNotIn('swc', str(m.get('source', '')))
        self.assertEqual(SwcDraft(PLANNER, [], mode='swc').stats.mode, 'swc')

    def test_challenge_planner_uses_draft_engine(self):
        from rta_challenge.runtime import Planner
        reader = SimpleNamespace(controller=SimpleNamespace(data={}, planner=SimpleNamespace(catalog={'monsters': {}, 'skills': {}})))
        session = SimpleNamespace(data={}, save=Mock())
        p = Planner(reader, session)
        p.draft = Mock(); p.draft.last = {}
        p.draft.pick.return_value = (ANAVEL, [ANAVEL])
        f = {'verified': True, 'stage': 'pick', 'stage_id': 'pick:0:1', 'match_id': 'm', 'own_turn': True, 'own': [],
             'tentative': [], 'opponent': ['opponent:0'], 'available': [RAMAEL, ANAVEL], 'pick_count': 1,
             'monster_ids': {'opponent:0': OPP}}
        self.assertEqual(p.choose(f), ('pick', ANAVEL))
        self.assertEqual(p.draft.pick.call_args[0][2], [OPP])


class OwnSynergy(unittest.TestCase):
    """2026-11-21 10:15: pairs that win together in the mode's own records lift the
    partner pick (all modes, one engine); single win rates alone are not double counted."""
    A, B, C, D = '29111', '19212', '17411', '21811'   # B and C have the same single record

    def rows(self, n=12):
        rows = []
        for i in range(n):   # A+B and D+C win 9/12, A+C and D+B win 3/12 -> B and C each 50% alone
            good, bad = ('victory', 'defeat') if i % 4 else ('defeat', 'victory')
            for pair, result in (((self.A, self.B), good), ((self.A, self.C), bad),
                                 ((self.D, self.C), good), ((self.D, self.B), bad)):
                rows.append({'id': f'{pair}{i}', 'result': result,
                             'draft': {'own': list(pair), 'remaining': list(pair), 'opponent': [OPP]}})
        return rows

    def test_pair_that_wins_together_scores_higher(self):
        for mode in ('swc', 'challenge'):
            s = SwcDraft(PLANNER, self.rows(), mode=mode).stats
            self.assertEqual(s.single[self.B], s.single[self.C])          # same record alone
            self.assertGreater(s.own_synergy(self.A, self.B), .05)
            self.assertLess(s.own_synergy(self.A, self.C), -.05)
            self.assertAlmostEqual(s.own_synergy(self.A, self.B), s.own_synergy(self.B, self.A))

    def test_small_sample_is_shrunk(self):
        few = SwcDraft(PLANNER, self.rows(2), mode='swc').stats.own_synergy(self.A, self.B)
        many = SwcDraft(PLANNER, self.rows(12), mode='swc').stats.own_synergy(self.A, self.B)
        self.assertLess(abs(few), abs(many))
        self.assertEqual(SwcDraft(PLANNER, [], mode='swc').stats.own_synergy(self.A, self.B), 0.0)

    def test_pick_follows_partner_synergy(self):
        d = SwcDraft(PLANNER, self.rows(), mode='challenge')
        self.assertEqual(d.pick([self.B, self.C], [self.A], [OPP], 1)[0], self.B)
        d.policy._rank_picks.cache_clear()
        self.assertEqual(d.pick([self.B, self.C], [self.D], [OPP], 1)[0], self.C)


class HiddenBanRecord(unittest.TestCase):
    """2026-11-21: the red ban mark hides the selected portrait on the confirm frame;
    our_ban stayed empty (17/57 SWC matches) and the banned monster counted as fielded."""
    def runner(self):
        from rta_challenge.runtime import Runner
        r = Runner.__new__(Runner)
        r.session = SimpleNamespace(data={'current': {'id': 'm'}}, save=Mock())
        return r

    def test_ban_hidden_by_red_mark_is_recorded_all_modes(self):
        from rta_challenge.swc_draft import fielded
        own = ['21811', '35312', '19712', '25313', '21012']
        full = {'opponent:0': '15713', 'opponent:1': '18314', 'opponent:2': '23115', 'opponent:3': '17913', 'opponent:4': '26815'}
        hidden = {k: v for k, v in full.items() if k != 'opponent:2'}
        r = self.runner()
        r.note_draft({'verified': True, 'stage': 'ban', 'own': own, 'monster_ids': full, 'roster_identity_verified': True})
        r.note_draft({'verified': True, 'stage': 'ban', 'own': own, 'monster_ids': hidden, 'roster_identity_verified': True,
                      'selected_ban': 'opponent:2'})
        r.note_draft({'verified': True, 'stage': 'leader', 'remaining': own[:4], 'selected_leader': '25313'})
        d = r.session.data['current']['draft']
        self.assertEqual(d['our_ban'], '23115')                       # Beelzebub, hidden by the mark
        self.assertEqual(sorted(d['opponent']), sorted(full.values()))
        self.assertNotIn('23115', fielded(d)[1])

    def test_load_matches_fills_missing_ban_from_history(self):
        import json, tempfile
        from pathlib import Path
        from rta_challenge.swc_draft import load_matches
        folder = Path(tempfile.mkdtemp())
        rec = {'mode': 'swc', 'account': 'account1', 'matches': [
            {'id': 'a', 'result': 'defeat', 'draft': {'own': ['1'], 'remaining': ['1'], 'opponent': ['x', 'y']}}]}
        (folder / 'managed-account1.json').write_text(json.dumps(rec), encoding='utf8')
        (folder / 'draft-history.jsonl').write_text(json.dumps(
            {'id': 'a', 'result': 'defeat', 'draft': {'own': ['1'], 'remaining': ['1'], 'opponent': ['x', 'y'], 'our_ban': 'y'}}) + '\n',
            encoding='utf8')
        m = load_matches(folder, mode='swc')[0]
        self.assertEqual(m['draft']['our_ban'], 'y')
        self.assertEqual(m['draft']['remaining'], ['1'])


if __name__ == '__main__':
    unittest.main()
