"""2026-11-27 15:15 옥절 7th match (dfbeda01): 차우 healed back to 98% twice and was still hit all match (design 26)."""
import unittest

from rta_local.policy import focus_target_order, note_heal_rebounds, heal_futile
from swmanager.skill_catalog import UnitState


def unit(id, hp, **kw):
    return UnitState(id, hp, uid='uid:' + id, **kw)


class HealReboundTests(unittest.TestCase):
    def test_counts_only_recoveries_from_70_to_90(self):
        focus = {}
        hps = [.98, .91, .65, .56, .98, .73, .98, .53, .53, .98]   # live 차우 sequence (rounded; live sees each dip on many frames)
        reached = []
        for hp in hps:
            reached += note_heal_rebounds(focus, [{'uid': 'uid:chau', 'hp': hp}])
        self.assertEqual(focus['rebounds']['uid:chau'], 2)
        self.assertEqual(reached, ['uid:chau'])
        self.assertEqual(heal_futile(focus), {'uid:chau'})

    def test_one_frame_misread_is_not_a_heal(self):
        focus = {}
        for hp in (.28, .99, .22, .94, .21, .96):
            note_heal_rebounds(focus, [{'uid': 'uid:x', 'hp': hp}])
        self.assertEqual(heal_futile(focus), set())

    def test_noise_and_one_rebound_do_not_count(self):
        focus = {}
        for hp in (.98, .80, .95, .62, .62, .97, .85, None, 1.4):
            note_heal_rebounds(focus, [{'uid': 'uid:x', 'hp': hp}])
        self.assertEqual(heal_futile(focus), set())

    def test_futile_focus_goes_behind_other_enemy(self):
        chau = unit('chau', .98); angela = unit('angela', .99)
        self.assertEqual(focus_target_order([chau, angela], {'target_uid': 'uid:chau'})[0].id, 'chau')
        ctx = {'target_uid': 'uid:chau', 'rebounds': {'uid:chau': 2}}
        self.assertEqual(focus_target_order([chau, angela], ctx)[0].id, 'angela')

    def test_futile_enemy_in_finish_range_is_still_finished(self):
        chau = unit('chau', .2); angela = unit('angela', .99)
        ctx = {'target_uid': 'uid:chau', 'rebounds': {'uid:chau': 2}}
        self.assertEqual(focus_target_order([chau, angela], ctx)[0].id, 'chau')

    def test_futile_enemy_kept_when_others_are_invincible(self):
        chau = unit('chau', .98); angela = unit('angela', .99, buffs={'invincible'})
        ctx = {'target_uid': 'uid:chau', 'rebounds': {'uid:chau': 2}}
        self.assertEqual(focus_target_order([chau, angela], ctx)[0].id, 'chau')


if __name__ == '__main__':
    unittest.main()
