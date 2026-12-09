"""Design 25 §12 (2026-11-25 user): Wind Oracle (Seara) must not use skills 2/3 on an immune enemy."""
import unittest

from rta_local.skill_rules import rule, wasted
from swmanager.skill_catalog import UnitState

SEARA, GIANA, VANESSA = '15713', '15715', '13812'


def enemy(uid, buffs=(), immunity=False):
    return UnitState(id=uid, hp=.8, buffs=set(buffs), debuffs=set(), uid=uid, immunity=immunity)


class ImmunityRules(unittest.TestCase):
    def test_seara_bomb_and_detonator_wasted_on_immune(self):
        e = enemy('e0', immunity=True)
        self.assertTrue(wasted(SEARA, 2, e))
        self.assertTrue(wasted(SEARA, 3, e))
        self.assertFalse(wasted(SEARA, 2, enemy('e1')))

    def test_immunity_buff_name_counts(self):
        self.assertTrue(wasted(SEARA, 2, enemy('e0', buffs={'immunity'})))

    def test_strip_first_skill_still_used(self):
        # Giana 3: removes buffs first, then stuns -> answers immunity.
        self.assertFalse(wasted(GIANA, 3, enemy('e0', immunity=True)))
        self.assertTrue(rule(GIANA, 3)['strip_first'])

    def test_detonator_needs_our_bomb_when_tracked(self):
        self.assertTrue(wasted(SEARA, 3, enemy('e0'), bombs=set()))
        self.assertFalse(wasted(SEARA, 3, enemy('e0'), bombs={'e0'}))

    def test_damage_skill_blocked_by_invincible_not_immunity(self):
        self.assertTrue(wasted(SEARA, 1, enemy('e0', buffs={'invincible'})))
        self.assertFalse(wasted(VANESSA, 1, enemy('e0', immunity=True)))


if __name__ == '__main__':
    unittest.main()
