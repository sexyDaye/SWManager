"""2026-11-29 user rules: spread single-target disables over threats; never wake a sleeping enemy;
Dark Occult skill 2 first when allies need care."""
import unittest
from types import SimpleNamespace as U

from rta_local import policy


def unit(uid, hp=1.0, debuffs=(), buffs=(), cid=None):
    return U(uid=uid, id=uid, hp=hp, alive=True, selectable=True, debuffs=list(debuffs), buffs=list(buffs),
             com2us_id=cid, affinity=None, status_turns=None)


STUN = {'aoe': False, 'effects': [{'role': 'control', 'name': 'Stun', 'self': False, 'conditional': False, 'chance': 100}]}
SLEEP = {'aoe': False, 'effects': [{'role': 'control', 'name': 'Sleep', 'self': False, 'conditional': False, 'chance': 100}]}
WEAK_SLEEP = {'aoe': False, 'effects': [{'role': 'control', 'name': 'Sleep', 'self': False, 'conditional': False, 'chance': 15}]}


class Spread(unittest.TestCase):
    def setUp(self):
        self.danger = policy.danger
        policy.danger = lambda u: {'a': 50, 'b': 40, 'c': 30}.get(u.uid, 20)

    def tearDown(self):
        policy.danger = self.danger

    def test_sleeping_enemy_goes_last_unless_finishable(self):
        order = policy.kill_order([unit('a', debuffs=['sleep']), unit('b'), unit('c')])
        self.assertEqual(order[-1].uid, 'a')
        order = policy.kill_order([unit('a', hp=.1, debuffs=['sleep']), unit('b'), unit('c')])
        self.assertEqual(order[0].uid, 'a')

    def test_stun_moves_off_an_already_stunned_kill_target(self):
        ranked = policy.kill_order([unit('a', debuffs=['stun']), unit('b'), unit('c')])
        self.assertEqual(policy.control_spread_target(ranked, STUN).uid, ranked[1].uid if ranked[0].uid == 'a' else 'b')

    def test_stun_goes_to_another_free_enemy(self):
        # 2026-11-29 20:10: replays (심판자 3) put a single-target hard CC on a non-focus enemy 22/26 times.
        ranked = policy.kill_order([unit('a'), unit('b'), unit('c')])
        pick = policy.control_spread_target(ranked, STUN)
        self.assertIsNotNone(pick)
        self.assertIsNot(pick, ranked[0])

    def test_stun_stays_when_no_other_free_enemy(self):
        ranked = policy.kill_order([unit('a'), unit('b', debuffs=['freeze'])])
        self.assertIs(policy.control_spread_target(ranked, STUN), None)

    def test_sleep_goes_to_the_most_dangerous_other_enemy(self):
        ranked = policy.kill_order([unit('a'), unit('b'), unit('c')])
        pick = policy.control_spread_target(ranked, SLEEP)
        self.assertIsNotNone(pick)
        self.assertIsNot(pick, ranked[0])

    def test_low_chance_sleep_proc_keeps_normal_targeting(self):
        ranked = policy.kill_order([unit('a'), unit('b'), unit('c')])
        self.assertIsNone(policy.control_spread_target(ranked, WEAK_SLEEP))

    def test_finishable_kill_target_is_not_skipped(self):
        ranked = policy.kill_order([unit('a', hp=.1, debuffs=['stun']), unit('b')])
        self.assertIsNone(policy.control_spread_target(ranked, STUN))


if __name__ == '__main__':
    unittest.main()
