"""Design 43: Special League 20-star draft engine (user 2026-12-14)."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def stats_ids():
    rows = json.loads((ROOT / 'data-reference/special-league/s35sl-lucksack.json').read_text(encoding='utf-8'))
    return {r['slug']: k for k, r in rows['monsters'].items()}


class Stars(unittest.TestCase):
    def test_natural_stars(self):
        from rta_local import special_league as sl
        ids = stats_ids()
        self.assertEqual(sl.stars(ids['eshir-2a']), 3)     # 2nd awakening keeps the natural grade
        self.assertEqual(sl.stars(ids['sisroo-2a']), 2)
        self.assertEqual(sl.stars(ids['roid-2a']), 2)
        self.assertEqual(sl.stars(ids['leo']), 5)
        self.assertEqual(sl.stars(ids['clara']), 4)
        self.assertEqual(sl.stars('99999'), 5)             # unknown -> never over budget

    def test_every_favorite_is_known(self):
        from rta_local import special_league as sl
        for name in ('world-arena-account1', 'world-arena-account2', 'world-arena-account3',
                     'world-arena-account3-hunik'):
            fav = json.loads((ROOT / 'profiles' / (name + '.json')).read_text(encoding='utf-8'))['favorites']
            self.assertTrue(all(str(i) in sl.star_table() for i in fav), name)

    def test_rules(self):
        from rta_local import special_league as sl
        self.assertEqual((sl.rules()['budget'], sl.rules()['picks']), (20, 5))

    def test_budget_and_fill(self):
        from rta_local.special_league import StarBudget, best_fill
        ids = stats_ids()
        five = [ids['leo'], ids['moore'], ids['layla'], ids['giana']]
        b = StarBudget(20, 5)
        own = five[:3]                                     # 15 stars, two picks left
        pool = [five[3], ids['eshir-2a'], ids['sisroo-2a']]
        self.assertFalse(b.feasible(own, five[3], pool, 1))     # 15 + 5 + 2 = 22
        self.assertTrue(b.feasible(own, ids['eshir-2a'], pool, 1))   # 15 + 3 + 2 = 20
        self.assertEqual(b.min_fill(pool, 2), 5)
        self.assertIsNone(b.min_fill(pool, 4))
        st = b.state(own, [five[3]], pool)
        self.assertEqual((st['used'], st['slots'], st['ok']), (20, 1, False))
        values = {five[3]: 50, ids['eshir-2a']: 10, ids['sisroo-2a']: 8}
        self.assertEqual(best_fill(values, pool, 2, 5), 18)     # only 3 + 2 fit
        self.assertEqual(best_fill(values, pool, 1, 5), 50)
        self.assertIsNone(best_fill(values, pool, 2, 4))
        self.assertEqual(best_fill(values, pool, 0, 0), 0)


class Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        ids = stats_ids()
        cls.ids = ids
        cls.fav5 = [str(i) for i in json.loads(
            (ROOT / 'profiles/world-arena-account1.json').read_text(encoding='utf-8'))['favorites']]
        cls.cheap = [ids[s] for s in ('eshir-2a', 'sisroo-2a', 'roid-2a', 'lulu-and-friends-2a', 'seren-2a',
                                      'gina-2a', 'racuni', 'tablo', 'clara')]
        cls.fav = cls.fav5 + cls.cheap

    def policy(self):
        from rta_local.special_league import SpecialLeaguePolicy
        p = SpecialLeaguePolicy(self.planner)
        p.sl_pool = list(self.fav)
        return p

    def total(self, ids):
        from rta_local.special_league import stars
        return sum(stars(i) for i in ids)

    def test_three_fives_force_cheap_pair(self):
        from rta_local.special_league import stars
        p = self.policy()
        own = self.fav5[:3]
        pool = [i for i in self.fav if i not in own]
        order = p.pick_order(pool, own, 'account1', (), picks_left=2)
        self.assertLessEqual(self.total(own + order[:2]), 20)
        self.assertTrue(all(stars(i) <= 3 for i in order[:2]))
        self.assertFalse(p.sl_last['no_legal_pick'])

    def test_opener_and_full_draft_stay_in_budget(self):
        p = self.policy()
        own = []
        for n in (1, 2, 2):            # first pick, then two rounds of two (5 picks)
            pool = [i for i in self.fav if i not in own]
            order = p.pick_order(pool, own, 'account1', ('13812',), picks_left=n)
            own += order[:n]
            self.assertLessEqual(self.total(own) + 2 * (5 - len(own)), 20, own)   # cheapest left is 2 stars
        self.assertEqual(len(set(own)), 5)
        self.assertLessEqual(self.total(own), 20)

    def test_sl_prior_ranks_known_monsters(self):
        p = self.policy()
        self.assertGreater(p.sl_prior(self.ids['eshir-2a']), 15)
        self.assertLess(p.sl_prior(self.ids['iunu']), 0)
        self.assertEqual(p.sl_prior('99999'), 0.0)       # 13812 is in the full table since design 43 §7
        self.assertIn('sl_prior', p.individual_terms(self.ids['eshir-2a'], (), 'account1', ()))

    def test_only_fives_reports_no_legal_pick(self):
        p = self.policy()
        p.sl_pool = list(self.fav5)
        own = self.fav5[:3]
        order = p.pick_order(self.fav5[3:], own, 'account1', (), picks_left=2)
        self.assertTrue(p.sl_last['no_legal_pick'])
        self.assertEqual(sorted(order), sorted(i for i in self.fav5[3:] if i in p.own))

    def controller(self):
        from rta_local.special_league import SpecialLeagueController
        c = SpecialLeagueController('account1', self.fav, planner=self.planner)
        c.pick_hold_path = ROOT / 'tests' / 'no-such-profile.json'
        c.budget.reserve('m1', 30)
        return c

    def frame(self, own, available, tentative=(), count=2, confirm=False):
        return {'verified': True, 'account': 'account1', 'captured_at': 99.9, 'stage': 'pick', 'stage_id': 'pick:3',
                'match_id': 'm1', 'own_turn': True, 'own': list(own), 'opponent': ['opponent:0'],
                'monster_ids': {'opponent:0': '13812'}, 'tentative': list(tentative), 'available': list(available),
                'pick_count': count, 'confirm_enabled': confirm, 'pool_verified': True, 'pool_page_key': 'p0',
                'pool_gestures': {}}

    def test_controller_picks_within_budget(self):
        from rta_local.special_league import stars
        c = self.controller()
        own = self.fav5[:3]
        avail = [i for i in self.fav if i not in own]
        action = c.plan(self.frame(own, avail), 100.0)
        self.assertEqual(action.kind, 'pick')
        self.assertLessEqual(stars(action.value), 3)

    def test_controller_never_confirms_over_budget(self):
        c = self.controller()
        own = self.fav5[:4]                       # 20 stars already
        bad = self.fav5[4]
        action = c.plan(self.frame(own, [bad] + self.cheap, tentative=[bad], count=1, confirm=True), 100.0)
        self.assertFalse(action is not None and action.kind == 'confirm_pick')

    def test_controller_confirms_legal_selection(self):
        c = self.controller()
        own = self.fav5[:3]
        good = [self.ids['eshir-2a'], self.ids['sisroo-2a']]
        action = c.plan(self.frame(own, good + self.fav5[3:], tentative=good, count=2, confirm=True), 100.0)
        self.assertEqual(action.kind, 'confirm_pick')

    def test_switch(self):
        from rta_local.policy import LocalController
        from rta_local.special_league import SpecialLeagueController, controller_class_for
        self.assertIs(controller_class_for({}), LocalController)
        self.assertIs(controller_class_for({'special_league': {'enabled': False}}), LocalController)
        self.assertIs(controller_class_for({'special_league': {'enabled': 'yes'}}), LocalController)
        self.assertIs(controller_class_for({'special_league': {'enabled': True}}), SpecialLeagueController)

    def test_world_arena_engine_unchanged(self):
        from rta_local.policy import DraftPolicy
        p = DraftPolicy(self.planner)
        self.assertNotIn('sl_prior', p.individual_terms(self.fav5[0], (), 'account1', ()))


if __name__ == '__main__':
    unittest.main()
