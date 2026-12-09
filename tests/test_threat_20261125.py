"""Design 25 T1 (2026-11-25 user): a dealer's threat drops when its main skill was just used and
rises step by step every turn its cooldown runs, back to full when ready."""
import unittest

from rta_local.threat import EnemyState, active_skills, base_danger, threat

OLIVER = '25313'     # main skill s3 (cooldown 5 at max level)
LEO = '16613'        # Dragon Knight Leo: s2 stronger at low HP, ignores DEF <= 30% (Chow/Laika/Jager s2 scale on dead allies)
WOOSA = '18611'


class Readiness(unittest.TestCase):
    def test_unobserved_enemy_is_worst_case(self):
        e = EnemyState('e0', OLIVER)
        self.assertTrue(all(e.readiness(s) == 1.0 for s in active_skills(OLIVER)))

    def test_drop_after_main_skill_then_progressive_rise(self):
        # Pure readiness curve (design 25). Design 26's next-action floor (cd_left <= 1 -> usable on its
        # next action) moves the jump one turn earlier; that is covered in test_kill_priority_20261125.
        from unittest import mock
        import rta_local.threat as T
        patch = mock.patch.object(T, 'kp_enabled', return_value=False)
        patch.start(); self.addCleanup(patch.stop)
        e = EnemyState('e0', OLIVER)
        full = threat(e)
        main = next(s for s in active_skills(OLIVER) if s['main'])
        e.used(main['slot'])
        values = [threat(e)]
        for _ in range(main['cooldown']):
            e.took_turn()
            values.append(threat(e))
        self.assertLess(values[0], full)
        self.assertEqual(values, sorted(values))                 # rises every turn
        self.assertAlmostEqual(values[-1], full, places=2)       # back to full when ready
        steps = [b - a for a, b in zip(values, values[1:])]
        self.assertLess(steps[0], steps[-1])                     # slow first, steep right before ready


class Ordering(unittest.TestCase):
    def test_dealer_with_main_skill_on_cooldown_below_loaded_dealer(self):
        a, b = EnemyState('e0', OLIVER), EnemyState('e1', OLIVER)
        a.used(next(s for s in active_skills(OLIVER) if s['main'])['slot'])
        self.assertLess(threat(a), threat(b))

    def test_dealer_base_above_support(self):
        # 2026-11-25: dealer tiers now include the in-game build stats (Shi Hou speed / crit dmg /
        # ATK% -> D1; Woosa speed / HP% / HP% -> support).
        self.assertGreater(base_danger('16811'), base_danger(WOOSA))

    def test_unknown_enemy_is_neutral(self):
        self.assertEqual(threat(EnemyState('e0', None)), 20.0)

    def test_stunned_enemy_is_less_threatening(self):
        e = EnemyState('e0', OLIVER)
        self.assertLess(threat(e, debuffs={'stun'}), threat(e))

    def test_dragon_knight_burst_zone_raises_threat(self):
        e = EnemyState('e0', LEO)
        self.assertGreater(threat(e, hp=.25), threat(e, hp=.8))


if __name__ == '__main__':
    unittest.main()
