"""Design 28 (user 2026-11-26): ban/pick reasons from enemy threats vs our answers."""
import unittest
from unittest import mock

from rta_local.matchups import Matchup
from rta_local.policy import DraftPolicy


def M(threats=(), answers=(), jobs=()):
    return Matchup(frozenset(threats), frozenset(answers), frozenset(jobs), False, False)


class Stats:
    def threat(self, identity, own):
        return 0.0

    def pick_delta(self, *a):
        return 0.0

    def own_delta(self, *a):
        return 0.0

    def base(self, i):
        return 0.0

    def popularity(self, i):
        return 0.0

    def vs(self, *a):
        return 0.0

    def synergy(self, *a):
        return 0.0


def policy():
    p = DraftPolicy.__new__(DraftPolicy)
    p.stats = Stats()
    p.fixed_stats = True
    p.tiers = {}
    p.monsters = {}
    p.enemy = {
        'D1': M(threats=('debuff',)),                 # debuffer
        'D2': M(threats=('debuff', 'lockout')),       # debuffer + control
        'B': M(threats=('burst',)),                   # burst dealer
        'H': M(threats=('healing',)),
        'T': M(threats=('team_atb',)),
    }
    p.own = {
        'dealer': M(answers=('raw_pressure',), jobs=('damage',)),
        'tank': M(answers=('durable_pressure',), jobs=('damage',)),
        'cleanser': M(answers=('team_cleanse', 'team_immunity'), jobs=('support',)),
        'shield': M(answers=('team_protection',), jobs=('support',)),
        'reviver': M(answers=('revive',), jobs=('support',)),
    }
    return p


OPP = ['D1', 'D2', 'B', 'H', 'T']
SLOTS = {'o%d' % i: c for i, c in enumerate(OPP)}


class Coverage(unittest.TestCase):
    def setUp(self):
        self.p = policy()
        self.patch = mock.patch.object(DraftPolicy, 'category_mult', staticmethod(lambda k: 1.0))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        mock.patch('rta_local.match_review.threat_adj', lambda c: 0.0).start()
        self.addCleanup(mock.patch.stopall)

    def ban(self, own):
        slot = self.p.ban(list(SLOTS), SLOTS, own)
        return SLOTS[slot]

    def test_no_cleanse_or_immunity_bans_a_debuffer(self):
        # user example: many debuff monsters, no immunity on our side -> ban the debuffer
        self.assertEqual(self.ban(['dealer', 'tank', 'shield', 'reviver']), 'D2')

    def test_with_cleanser_the_debuffers_are_answered(self):
        own = ['dealer', 'tank', 'cleanser', 'shield', 'reviver']
        banned = self.ban(own)
        self.assertNotIn(banned, ('D1', 'D2'))   # answered -> another threat (tempo / burst) is banned
        cov = self.p.coverage(OPP, own)
        self.assertGreaterEqual(cov['debuff']['coverage'], .8)   # cleanse 13 of best 15
        self.assertIn('cleanser', cov['debuff']['providers'])

    def test_explain_ban_has_uncovered_reasons_and_team(self):
        e = self.p.explain_ban(list(SLOTS), SLOTS, ['dealer', 'tank'])
        d2 = next(s for s in e['slots'] if s['id'] == 'D2')
        self.assertIn('debuff', d2['uncovered'])
        self.assertIn('debuff', e['team'])
        self.assertEqual(e['team']['debuff']['sources'], ['D1', 'D2'])
        text = self.p.coverage_text(e['team'])
        self.assertIn('디버프', text)

    def test_pick_gap_fill_prefers_the_missing_answer(self):
        own = ('dealer', 'tank')
        self.assertGreater(self.p.gap_fill('cleanser', own, OPP), self.p.gap_fill('dealer', own, OPP))
        rows = self.p.explain(['cleanser'], own, None, OPP)
        self.assertIn('debuff', rows[0]['covers_gaps'])


if __name__ == '__main__':
    unittest.main()
