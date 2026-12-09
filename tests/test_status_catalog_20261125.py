"""Design 25 §14 (2026-11-25 user: "모든 버프와 디버프에 대한 이해 … 피해반사나 다른것들도"):
every status has a meaning the engine uses."""
import unittest

from rta_local.policy import effective_hp, kill_order, priority_rank
from rta_local.status_catalog import STATUS, effects
from rta_local.threat import EnemyState, threat
from swmanager.skill_catalog import UnitState

OLIVER = '25313'


def unit(uid, hp, cid=None, buffs=(), debuffs=()):
    return UnitState(id=uid, hp=hp, com2us_id=cid, buffs=set(buffs), debuffs=set(debuffs), uid=uid)


class Catalog(unittest.TestCase):
    def test_all_44_official_icons_have_a_meaning(self):
        self.assertEqual(len(STATUS), 44)
        self.assertTrue(all(v.get('ko') and v.get('icon') for v in STATUS.values()))

    def test_reflect_and_counter_move_a_target_later(self):
        plain = unit('e0', .7, OLIVER)
        mirror = unit('e1', .7, OLIVER, buffs={'reflect'})
        self.assertLess(priority_rank(mirror), priority_rank(plain))
        self.assertEqual(kill_order([mirror, plain])[0].id, 'e0')

    def test_shield_and_brand_change_effective_hp(self):
        self.assertGreater(effective_hp(unit('e0', .5, buffs={'shield'})), .5)
        self.assertLess(effective_hp(unit('e0', .5, debuffs={'brand'})), .5)

    def test_silence_and_attack_up_change_threat(self):
        e = EnemyState('e0', OLIVER)
        self.assertLess(threat(e, debuffs={'silence'}), threat(e))
        self.assertGreater(threat(e, buffs={'attack_up'}), threat(e))

    def test_stun_disables(self):
        self.assertTrue(effects(debuffs={'stun'})['disabled'])
        self.assertIn('endure', effects(buffs={'endure'})['no_kill'])


if __name__ == '__main__':
    unittest.main()
