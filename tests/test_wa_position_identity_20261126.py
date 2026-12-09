"""Design 29 (2026-11-26): opponents stand right->left in draft order (alternate layout), banned pick out."""
import unittest
from types import SimpleNamespace

from swmanager.world_arena_adapter import WorldScreenAdapter, OPP_ALTERNATE, OPP


class PositionIdentity(unittest.TestCase):
    def adapter(self, banned_slot='opponent:4', layout='alternate'):
        a = WorldScreenAdapter.__new__(WorldScreenAdapter)
        a.account = 'account2'
        a.controller = SimpleNamespace(planner=SimpleNamespace(monsters={}))
        # match aec0a93c (2026-11-26): single=blonde, c2top=twin-tail, c3top=white-haired, c2bottom=red king, c3bottom=banned
        a.match_opponents = {'m': {'opponent:0': 'SINGLE', 'opponent:1': 'C2TOP', 'opponent:2': 'C3TOP',
                                   'opponent:3': 'C2BOT', 'opponent:4': 'C3BOT'}}
        a.match_banned_slots = {'m': {banned_slot}}
        a.match_layout = {'m': layout}
        return a

    def enemies(self, xs):
        return [{'uid': 'u%d' % i, 'hp': 1.0, 'point': [x, 300]} for i, x in enumerate(xs)]

    def test_alternate_layout_right_to_left_in_draft_order(self):
        got = self.adapter().position_identities('m', self.enemies([300, 471, 628, 784]))
        self.assertEqual(got, {'u3': 'SINGLE', 'u2': 'C2TOP', 'u1': 'C2BOT', 'u0': 'C3TOP'})

    def test_banned_first_pick_shifts_everyone(self):
        # match 83335799: the single slot was banned
        got = self.adapter('opponent:0').position_identities('m', self.enemies([300, 471, 628, 784]))
        self.assertEqual(got, {'u3': 'C2TOP', 'u2': 'C2BOT', 'u1': 'C3TOP', 'u0': 'C3BOT'})

    def test_dead_enemy_keeps_the_others_in_place(self):
        got = self.adapter().position_identities('m', self.enemies([300, 784]))
        self.assertEqual(got, {'u1': 'SINGLE', 'u0': 'C3TOP'})

    def test_primary_layout_single_is_the_fifth_pick(self):
        # 옥절 6cc1f64e: single (opponent:0) banned; colA top, colA bottom, colB top, colB bottom stand right -> left
        got = self.adapter('opponent:0', layout='primary').position_identities('m', self.enemies([300, 471, 628, 784]))
        self.assertEqual(got, {'u3': 'C2TOP', 'u2': 'C2BOT', 'u1': 'C3TOP', 'u0': 'C3BOT'})

    def test_unverified_layout_or_unknown_ban_is_not_used(self):
        self.assertEqual(self.adapter(layout=None).position_identities('m', self.enemies([784])), {})
        a = self.adapter()
        a.match_banned_slots = {'m': set()}
        self.assertEqual(a.position_identities('m', self.enemies([784])), {})

    def test_position_wins_in_identify_enemies(self):
        a = self.adapter()
        a.controller = SimpleNamespace(planner=SimpleNamespace(monsters={k: {'element': 'fire'} for k in
                                                                            ('SINGLE', 'C2TOP', 'C2BOT', 'C3TOP', 'C3BOT')}))
        out = a.identify_enemies('m', None, self.enemies([300, 471, 628, 784]))
        self.assertEqual([e.get('com2us_id') for e in out], ['C3TOP', 'C2BOT', 'C2TOP', 'SINGLE'])


if __name__ == '__main__':
    unittest.main()


class BanChoiceFallback(unittest.TestCase):
    def test_our_ban_choice_stands_in_for_an_unread_red_mark(self):
        # 옥절 a28f5d7a: primary layout, our ban opponent:2 chosen but no red mark read
        a = PositionIdentity().adapter('opponent:2', layout='primary')
        a.match_banned_slots = {'m': set()}
        a.match_ban_choice = {'m': 'opponent:2'}
        got = a.position_identities('m', [{'uid': 'u%d' % i, 'point': [x, 170]} for i, x in ((1, 306), (2, 473), (3, 631), (4, 790))])
        self.assertEqual(got, {'u4': 'C2TOP', 'u3': 'C2BOT', 'u2': 'C3BOT', 'u1': 'SINGLE'})


class ExtraEnemies(unittest.TestCase):
    def test_more_than_four_keeps_the_closest_per_position(self):
        a = PositionIdentity().adapter()
        t = [{'id': 'enemy:%d' % i, 'side': 'enemy', 'hp': hp, 'point': [x, 170]}
             for i, (x, hp) in enumerate(((300, .99), (471, .98), (628, .99), (784, .99), (600, .06)))]
        t.append({'id': 'ally:0', 'side': 'ally', 'hp': .9, 'point': [300, 400]})
        out = a.drop_extra_enemies(t, 'm')
        self.assertEqual(sorted(u['id'] for u in out), ['ally:0', 'enemy:0', 'enemy:1', 'enemy:2', 'enemy:3'])

    def test_four_or_fewer_untouched(self):
        a = PositionIdentity().adapter()
        t = [{'id': 'enemy:0', 'side': 'enemy', 'hp': .5, 'point': [300, 170]}]
        self.assertIs(a.drop_extra_enemies(t, 'm'), t)
