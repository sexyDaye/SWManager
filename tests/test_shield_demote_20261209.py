"""옥절 재계획 1 (2026-12-09): a shielded enemy goes one class later (design 26, docs/okjeol/season-end-plan-20261209.md)."""
import unittest
from unittest.mock import patch

from swmanager.skill_catalog import UnitState
from rta_local import policy
from rta_local.policy import kill_order, priority_rank


def enemy(i, hp, buffs=(), debuffs=(), cid=None):
    u = UnitState(id=f'enemy:{i}', hp=hp, buffs=set(buffs), debuffs=list(debuffs), uid=f'u{i}')
    return u


class ShieldDemote(unittest.TestCase):
    def test_shield_drops_one_class(self):
        plain, shielded = enemy(0, .8), enemy(1, .8, {'shield'})
        with patch.object(policy, 'danger', return_value=40):      # class S (34+)
            self.assertEqual(priority_rank(plain), 3)
            self.assertEqual(priority_rank(shielded), 2)

    def test_same_class_unshielded_is_hit_first_even_with_more_hp(self):
        with patch.object(policy, 'danger', return_value=40):
            order = kill_order([enemy(0, .5, {'shield'}), enemy(1, .9)])
        self.assertEqual(order[0].id, 'enemy:1')

    def test_finishable_shielded_enemy_is_still_finished(self):
        with patch.object(policy, 'danger', return_value=40):
            order = kill_order([enemy(0, .2, {'shield'}), enemy(1, .9)])
        self.assertEqual(order[0].id, 'enemy:0')

    def test_switch_off_restores_old_order(self):
        real = policy.__dict__.get('_w')
        from rta_local import weights
        with patch.object(policy, 'danger', return_value=40), \
                patch.object(weights, 'w', side_effect=lambda k, d=None: False if k == 'kill.shield_demote' else d):
            self.assertEqual(priority_rank(enemy(1, .8, {'shield'})), 3)


if __name__ == '__main__':
    unittest.main()
