"""2026-11-26 8th match: inside one class the higher threat goes first unless the other is clearly lower HP."""
import unittest
from unittest import mock

from rta_local import policy
from rta_local.policy import kill_order
from swmanager.skill_catalog import UnitState


def unit(uid, hp):
    return UnitState(id=uid, hp=hp, com2us_id=None, buffs=set(), debuffs=set(), uid=uid)


THREAT = {'eleanor': 39.0, 'tessarion': 48.0, 'other': 20.0}


class KillValue(unittest.TestCase):
    def order(self, *units):
        with mock.patch.object(policy, 'danger', lambda u: THREAT[u.id]):
            return [u.id for u in kill_order(list(units))]

    def test_higher_threat_wins_at_near_equal_hp(self):
        self.assertEqual(self.order(unit('eleanor', .98), unit('tessarion', .99))[0], 'tessarion')

    def test_half_dead_same_class_enemy_is_finished_first(self):
        self.assertEqual(self.order(unit('eleanor', .53), unit('tessarion', .99))[0], 'eleanor')

    def test_class_still_comes_first(self):
        self.assertEqual(self.order(unit('other', .40), unit('tessarion', .99))[0], 'tessarion')


if __name__ == '__main__':
    unittest.main()
