"""2026-11-30 17:50 (user: 물발키리 숨 쉬는 동안 점수가 70 80 32로 왔다갔다): a slot whose enemy lost its uid on one
frame keeps that slot's monster id while the enemy count is unchanged; uids themselves stay strict."""
import unittest
from types import SimpleNamespace

from swmanager.world_arena_adapter import WorldScreenAdapter

CIDS = ['10001', '10002', '10003', '10004']


class CidCarry(unittest.TestCase):
    def setUp(self):
        a = WorldScreenAdapter.__new__(WorldScreenAdapter)
        a.account = 'account1'
        a.match_opponents = {'m': {i: c for i, c in enumerate(CIDS + ['10005'])}}
        a.match_banned = {'m': {'10005'}}
        a.controller = SimpleNamespace(planner=SimpleNamespace(monsters={}))
        self.placed = {}
        a.position_identities = lambda match, enemies: dict(self.placed)
        self.a = a

    def frame(self, uids):
        enemies = [{'id': 'enemy:%d' % i, 'uid': u, 'hp': .9} for i, u in enumerate(uids)]
        self.a.identify_enemies('m', None, enemies)
        return [e.get('com2us_id') for e in enemies]

    def test_lost_uid_keeps_slot_monster(self):
        self.placed = {'u%d' % i: c for i, c in enumerate(CIDS)}
        self.assertEqual(self.frame(['u0', 'u1', 'u2', 'u3']), CIDS)
        self.placed = {}
        self.assertEqual(self.frame([None, None, None, None]), CIDS)

    def test_count_change_does_not_carry(self):
        self.placed = {'u%d' % i: c for i, c in enumerate(CIDS)}
        self.frame(['u0', 'u1', 'u2', 'u3'])
        self.placed = {}
        self.assertEqual(self.frame([None, None, None]), [None, None, None])

    def test_monster_held_by_another_enemy_is_not_duplicated(self):
        self.placed = {'u%d' % i: c for i, c in enumerate(CIDS)}
        self.frame(['u0', 'u1', 'u2', 'u3'])
        self.placed = {'u9': CIDS[1]}                       # slot 0 now named as slot 1's monster
        out = self.frame(['u9', None, 'u2x', 'u3x'])
        self.assertEqual(out.count(CIDS[1]), 1)


if __name__ == '__main__':
    unittest.main()
