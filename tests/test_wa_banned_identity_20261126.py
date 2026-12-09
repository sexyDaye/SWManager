"""2026-11-26 옥절 dab1b57d: a banned opponent ('아라곤') was named in battle."""
import unittest
from types import SimpleNamespace

from swmanager.world_arena_adapter import WorldScreenAdapter


class BannedNeverNamed(unittest.TestCase):
    def adapter(self):
        a = WorldScreenAdapter.__new__(WorldScreenAdapter)
        elements = {'1': 'fire', '2': 'water', '3': 'wind', '4': 'light', '5': 'dark'}
        a.controller = SimpleNamespace(planner=SimpleNamespace(monsters={k: {'element': v} for k, v in elements.items()}))
        a.match_opponents = {'m': {'opponent:%d' % i: str(i + 1) for i in range(5)}}
        a.match_banned = {'m': {'5'}}
        a.banner_identities = {('m', 'u4'): '5'}
        return a

    def test_banned_pick_is_not_a_candidate_or_banner_name(self):
        a = self.adapter()
        enemies = [{'uid': 'u%d' % i, 'hp': 1.0} for i in range(1, 5)]
        out = a.identify_enemies('m', None, enemies)
        self.assertNotIn('5', [e.get('com2us_id') for e in out])
        self.assertNotIn('5', a.enemy_identity.opponents)
        self.assertNotIn(('m', 'u4'), a.banner_identities)


if __name__ == '__main__':
    unittest.main()
