"""Design 26 2026-11-30 15:30: an A-class-or-higher enemy at effective HP <= kill.low_hp_class_bump counts one class
higher (top players' single-target picks follow the lowest-HP enemy; replay picks agreement 33% -> 37%).
2026-11-30 17:05: turned OFF in power-weights.json (winners and losers pick the lowest-HP enemy equally); these tests
switch it on to keep the code path tested, and one checks that the live setting is off."""
import unittest
from unittest import mock

from rta_local import policy as P
from rta_local import threat as T
from rta_local import weights
from swmanager.skill_catalog import UnitState

WOOSA, OLIVER = '18611', '25313'


class patched:
    """kill priority on (threat.w) and the class step at .60 unless given (rta_local.weights.w, read by policy)."""

    def __init__(self, bump=.60):
        real = weights.w
        self.p1 = mock.patch.object(T, 'w', side_effect=lambda p, d=None: True if p == 'kill_priority.enabled' else real(p, d))
        self.p2 = mock.patch('rta_local.weights.w',
                             side_effect=lambda p, d=None: bump if p == 'kill.low_hp_class_bump' else real(p, d))

    def __enter__(self):
        self.p1.__enter__(); self.p2.__enter__()

    def __exit__(self, *a):
        self.p2.__exit__(*a); self.p1.__exit__(*a)


def unit(uid, hp, cid=None, **kw):
    return UnitState(id=uid, hp=hp, com2us_id=cid, **kw)


class LowHpClassBump(unittest.TestCase):
    def test_damaged_identified_enemy_rises_one_class(self):
        with patched():
            full = P.priority_rank(unit('e1', .95, WOOSA))
            self.assertGreaterEqual(full, 2)
            self.assertEqual(P.priority_rank(unit('e1', .55, WOOSA)), min(P.TOP_CLASS, full + 1))

    def test_unidentified_enemy_keeps_its_class(self):
        with patched():
            self.assertEqual(P.priority_rank(unit('e0', .5)), P.priority_rank(unit('e0', .95)))

    def test_reflecting_enemy_does_not_rise(self):
        with patched():
            plain = P.priority_rank(unit('e1', .95, WOOSA, buffs={'reflect'}))
            self.assertEqual(P.priority_rank(unit('e1', .5, WOOSA, buffs={'reflect'})), plain)

    def test_weight_zero_turns_it_off(self):
        with patched(bump=0):
            self.assertEqual(P.priority_rank(unit('e1', .55, WOOSA)), P.priority_rank(unit('e1', .95, WOOSA)))

    def test_live_setting_is_off_20261130(self):
        self.assertEqual(weights.w('kill.low_hp_class_bump'), 0)

    def test_full_hp_s_plus_still_before_full_hp_s(self):
        with patched():
            order = P.kill_order([unit('e0', .9, WOOSA), unit('e1', .95, OLIVER)])
            self.assertEqual(order[0].id, 'e1')


if __name__ == '__main__':
    unittest.main()
