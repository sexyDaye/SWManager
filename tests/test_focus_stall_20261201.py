"""2026-12-01 09:44 희옥 aa54e580: 간달프 hit 24 turns while swinging 45%->86% (design 26 12-01)."""
import unittest

from rta_local.policy import (focus_target_order, note_focus_progress, heal_futile,
                              FOCUS_STALL_HITS)
from swmanager.skill_catalog import UnitState

# pre-hit HP of 간달프 on each of our target turns in the live match (T5..T34)
GANDALF = [.80, .918, .965, .835, .929, .882, .835, .671, .659, .659, .447, .612, .612, .729,
           .859, .682, .682, .788, .694, .859, .706, .859]


def unit(id, hp, **kw):
    return UnitState(id, hp, uid='uid:' + id, **kw)


class FocusStallTests(unittest.TestCase):
    def test_live_sequence_stalls_once_hp_is_back_near_start(self):
        # 8th hit .671 is >10% below the first (.80); it is back to .729 on the 14th own turn (live T21 of 36)
        focus = {}
        fired = [i for i, hp in enumerate(GANDALF) if note_focus_progress(focus, 'uid:g', hp, 't%d' % i)]
        self.assertEqual(fired, [13])
        self.assertGreaterEqual(fired[0] + 1, FOCUS_STALL_HITS)
        self.assertEqual(heal_futile(focus), {'uid:g'})

    def test_steady_progress_never_stalls(self):
        focus = {}
        for i, hp in enumerate([.98, .9, .85, .8, .76, .7, .66, .62, .58, .5]):
            self.assertFalse(note_focus_progress(focus, 'uid:t', hp, 't%d' % i))
        self.assertEqual(heal_futile(focus), set())

    def test_same_turn_rebind_counts_once(self):
        focus = {}
        for _ in range(20):
            note_focus_progress(focus, 'uid:g', .9, 'same-turn')
        self.assertEqual(focus['progress']['uid:g']['n'], 1)
        self.assertEqual(heal_futile(focus), set())

    def test_low_hp_target_is_not_marked(self):
        focus = {}
        for i in range(12):
            note_focus_progress(focus, 'uid:g', .28, 't%d' % i)
        self.assertEqual(heal_futile(focus), set())

    def test_bad_values_ignored(self):
        focus = {}
        for i, hp in enumerate([None, 1.4, -1, 'x']):
            self.assertFalse(note_focus_progress(focus, 'uid:g', hp, 't%d' % i))
        self.assertFalse(note_focus_progress(focus, None, .9, 't'))

    def test_stalled_focus_goes_behind_but_finish_and_protection_rules_hold(self):
        g = unit('g', .86); angela = unit('angela', .99)
        ctx = {'target_uid': 'uid:g', 'progress': {'uid:g': {'start': .8, 'n': 8, 'stalled': True}}}
        self.assertEqual(focus_target_order([g, angela], ctx)[0].id, 'angela')
        self.assertEqual(focus_target_order([unit('g', .2), angela], ctx)[0].id, 'g')
        self.assertEqual(focus_target_order([g, unit('angela', .99, buffs={'invincible'})], ctx)[0].id, 'g')


if __name__ == '__main__':
    unittest.main()
