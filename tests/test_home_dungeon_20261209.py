"""2026-12-09 21:47 훈익: after Normal 100 the Trial returned with a fixed 'dungeon:dragon' and paused on the
locked Dragon Hard (dungeon_hard_locked). Automatic returns use the account's own dungeon (user 12-09: 훈익 Giant,
others Death)."""
import unittest
from types import SimpleNamespace
from swmanager.dungeons import home_dungeon


class Store:
    def __init__(self, flags): self.flags = flags
    def flag(self, account, name, *value): return self.flags.get(name)


def worker(saved=None, account=None):
    return SimpleNamespace(id='account3', store=Store({'dungeon': saved}), account=account or {})


class HomeDungeon(unittest.TestCase):
    def test_saved_choice_wins(self):
        self.assertEqual(home_dungeon(worker('giant')), 'giant')
        self.assertEqual(home_dungeon(worker('death', {'morning_routine_dungeon': 'giant'})), 'death')

    def test_defaults_without_a_saved_choice(self):
        self.assertEqual(home_dungeon(worker(None, {'morning_routine_dungeon': 'giant'})), 'giant')  # 훈익
        self.assertEqual(home_dungeon(worker(None)), 'death')                                       # 다에·옥절·희옥
        self.assertEqual(home_dungeon(worker('nonsense')), 'death')

    def test_no_fixed_dragon_return_left(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1] / 'swmanager'
        for name in ('tower.py', 'arena.py', 'activity.py'):
            self.assertNotIn("'action':'dungeon:dragon'", (root / name).read_text(encoding='utf-8'), name)
            self.assertNotIn("'dungeon:dragon',lambda", (root / name).read_text(encoding='utf-8'), name)


if __name__ == '__main__':
    unittest.main()
