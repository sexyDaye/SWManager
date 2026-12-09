"""2026-11-27 20:45 옥절 30th (8d28a189): 렉시's heal-punishing passive one-shot 랙돌 while its threat read 44.7, and
올리버 at 21-27% with reflect + shield took every hit for 5 turns under the 'finish <=30%' rule."""
import unittest
from rta_local import threat
from rta_local.policy import finishable, kill_order
from swmanager.skill_catalog import UnitState


class HealPunish(unittest.TestCase):
    def test_lexy_kit_is_detected(self):
        self.assertTrue(threat.heal_punisher('19912'))
        self.assertFalse(threat.heal_punisher('25313'))      # 올리버
        self.assertFalse(threat.heal_punisher(None))

    def test_bonus_raises_lexy_threat(self):
        st = threat.EnemyState('u', '19912')
        with_rule = threat.threat(st)
        old = threat.heal_punisher
        threat.heal_punisher = lambda cid: False
        try:
            without = threat.threat(threat.EnemyState('u', '19912'))
        finally:
            threat.heal_punisher = old
        self.assertAlmostEqual(with_rule - without, threat.w('threat.heal_punish_bonus', 8.0), places=2)


class ReflectFinish(unittest.TestCase):
    def test_reflecting_low_enemy_is_not_finish_first(self):
        oliver = UnitState('enemy:3', .21, uid='oliver', buffs={'reflect', 'shield'})
        self.assertFalse(finishable(oliver))
        plain = UnitState('enemy:1', .21, uid='plain')
        self.assertTrue(finishable(plain))
        lexy = UnitState('enemy:0', .98, uid='lexy')
        self.assertNotEqual(kill_order([oliver, lexy])[0].uid, 'oliver')


if __name__ == '__main__':
    unittest.main()


class HealPunishDraft(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pathlib import Path
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import DraftPolicy
        root = Path(__file__).resolve().parents[1]
        cls.d = DraftPolicy(SkillPlanner.load(root / 'data-reference/swarfarm/catalog.json'))

    def test_healers_lose_points_against_a_heal_punisher(self):
        self.assertTrue(self.d.healer('16115'))                 # 니키 S2 heals
        self.assertFalse(self.d.healer('16615'))                # 랙돌
        self.assertEqual(self.d.heal_punish_penalty('16115', ['19912']), -self.d.HEAL_PUNISH_PICK)
        self.assertEqual(self.d.heal_punish_penalty('16115', ['25313']), 0.0)
        self.assertEqual(self.d.heal_punish_penalty('16615', ['19912']), 0.0)
        row = self.d.explain(['16115'], [], 'account2', ['19912'])[0]
        self.assertEqual(row['heal_punish'], -self.d.HEAL_PUNISH_PICK)
