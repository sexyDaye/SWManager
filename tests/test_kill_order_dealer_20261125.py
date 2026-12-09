"""2026-11-25 user: "무적일때안치고 어떤거부터 죽일지 (ex딜러)" — dealers before supports."""
import unittest

from rta_local.policy import kill_order
from swmanager.skill_catalog import UnitState


def unit(uid, hp, cid, buffs=(), debuffs=()):
    return UnitState(id=uid, hp=hp, com2us_id=cid, buffs=set(buffs), debuffs=set(debuffs), uid=uid)


class DealerFirst(unittest.TestCase):
    def test_higher_class_before_lower_hp(self):
        # 2026-11-26 user ("암키가 딜러인데 … 바네사는 62"): a proven dealer (Oliver, S+) before a
        # support-built monster at lower HP (Woosa, S). Earlier the reviver-first case was used here.
        woosa = unit('e0', .55, '18611')
        oliver = unit('e1', .80, '25313')
        self.assertEqual([u.id for u in kill_order([woosa, oliver])], ['e1', 'e0'])

    def test_finish_first_then_defense_break_moves_up_one_class(self):
        low = unit('e0', .25, '18611')                                   # finish
        haegang = unit('e2', .70, '23711', debuffs={'defense_break'})    # C -> B by defense break
        unknown = unit('e1', .45, None)                                   # unidentified = B
        self.assertEqual([u.id for u in kill_order([unknown, low, haegang])], ['e0', 'e2', 'e1'])

    def test_invincible_dealer_is_skipped(self):
        dealer = unit('e1', .20, '16811', buffs={'invincible'})
        support = unit('e0', .90, '18611')
        self.assertEqual(kill_order([dealer, support])[0].id, 'e0')

    def test_unknown_monster_is_not_a_dealer(self):
        a = unit('e0', .60, None)
        b = unit('e1', .50, None)
        self.assertEqual(kill_order([a, b])[0].id, 'e1')


if __name__ == '__main__':
    unittest.main()


class SoulProtection(unittest.TestCase):
    def test_soul_protected_low_enemy_is_not_finished_first(self):
        soul = unit('e0', .20, None, buffs={'soul_protection'})
        other = unit('e1', .28, None)
        self.assertEqual(kill_order([soul, other])[0].id, 'e1')

    def test_soul_icon_is_read_on_real_frame(self):
        from pathlib import Path
        from PIL import Image
        from rta_local.status_effects import StatusIcons
        root = Path(__file__).resolve().parents[1]
        img = Image.open(root / 'tests/fixtures/status-soul-20261125/soul.jpg').convert('RGB')
        names = {n for n, _, _, _ in StatusIcons().cells(img, (600, 59, 120, 8))}
        # 2026-11-25 §14: this wings tile is IMMUNITY (official icon), not soul protection.
        self.assertIn('immunity', names)
        self.assertNotIn('soul_protection', names)
        self.assertIn('invincible', names)


class FormsAndBursts(unittest.TestCase):
    def test_second_phase_rider_is_finished_first(self):
        rider = unit('e0', .58, None, buffs={'second_phase'})   # dismounted: effective .29
        other = unit('e1', .45, None)
        self.assertEqual(kill_order([other, rider])[0].id, 'e0')

    def test_dragon_knight_mid_hp_drops_one_class(self):
        ragdoll = unit('e0', .45, '16615')     # Dark Dragon Knight, burst below 30%
        woosa = unit('e1', .80, '18611')
        self.assertEqual(kill_order([ragdoll, woosa])[0].id, 'e1')
        ragdoll.hp = .25                        # finishable: first
        self.assertEqual(kill_order([ragdoll, woosa])[0].id, 'e0')
