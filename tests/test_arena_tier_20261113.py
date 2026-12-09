"""User 2026-11-13: Arena tier (points + ranking) shown as each account's theme."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.arena_tier import tier_for, read_lobby, label, theme

ROOT = Path(__file__).resolve().parents[1]


class Tier(unittest.TestCase):
    def test_table_needs_points_and_rank(self):
        self.assertEqual(tier_for(1218, 511), ('정복자', 3))
        self.assertEqual(tier_for(1218, 1200), ('정복자', 2))
        self.assertEqual(tier_for(1450, 30), ('수호자', 2))
        self.assertEqual(tier_for(1450, 600), ('정복자', 3))      # points alone are not enough
        self.assertEqual(tier_for(1600, 1), ('레전드', 0))
        self.assertEqual(tier_for(1060, 8000), ('도전자', 2))
        self.assertEqual(tier_for(900, None), ('도전자', 1))
        self.assertEqual(label({'tier': '정복자', 'stars': 3}), '정복자★★★')
        self.assertNotEqual(theme({'tier': '수호자'}), theme({'tier': '정복자'}))

    def test_real_lobby(self):
        path = ROOT / 'qa-native/arena-tier-20261113/t5.png'
        if not path.exists(): self.skipTest('frame required')
        self.assertEqual(read_lobby(Image.open(path).convert('RGB')), (1218, 511))


if __name__ == '__main__':
    unittest.main()


class StarLevelStyleTests(unittest.TestCase):
    """User 2026-11-13: within one colour, more stars look more ornate."""

    def test_more_stars_more_ornate(self):
        from swmanager.arena_tier import style
        for tier in ('수호자', '심판자', '정복자', '승부사', '도전자'):
            s1, s2, s3 = (style({'tier': tier, 'stars': n}) for n in (1, 2, 3))
            self.assertEqual(s1['main'], s3['main'])
            self.assertLess(s1['border'], s2['border']); self.assertLess(s2['border'], s3['border'])
            self.assertLess(s1['band'], s2['band']); self.assertLess(s2['band'], s3['band'])
            self.assertFalse(s1['inner'] or s1['glow'] or s1['badge_solid'] or s1['sparkles'])
            self.assertTrue(s2['inner'] and s2['badge_solid']); self.assertFalse(s2['glow'])
            self.assertTrue(s3['glow'] and s3['gradient'] and s3['sparkles'])
        legend = style({'tier': '레전드', 'stars': 0})
        self.assertEqual(legend['level'], 4); self.assertGreater(legend['sparkles'], 3)
        self.assertIsNone(style({}))
