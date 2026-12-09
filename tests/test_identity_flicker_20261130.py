"""2026-11-30 17:40 (다에 500e0130): a 67% enemy's uid flickered (enemy:5 / enemy:2 / none) between frames and every
target tap was rejected target_identity_changed for ~5 s. Same slot + same enemy count + planned uid not elsewhere +
same HP (<=3%) is the same monster; anything else is still rejected."""
import unittest
from unittest.mock import Mock

from swmanager.world_arena import Action
from swmanager.world_arena_runtime import GuardedDispatcher


def enemies(*rows):
    return [{'id': 'enemy:%d' % i, 'uid': uid, 'hp': hp} for i, (uid, hp) in enumerate(rows)]


def frame(at, rows):
    return {'account': 'account1', 'match_id': 'm', 'stage': 'turn', 'stage_id': 'turn:1', 'verified': True,
            'captured_at': at, 'actor_id': 'actor:a', 'own_turn': True, 'selected_skill': 1,
            'controls': {'target': {'enemy:%d' % i: (300 + 150 * i, 175) for i in range(len(rows))}},
            'enemies': enemies(*rows)}


PLAN = [('u1', .98), ('u2', .67), ('u3', .98), ('u4', .99)]


class IdentityFlicker(unittest.TestCase):
    def run_guard(self, fresh_rows):
        fresh = frame(10.1, fresh_rows)
        tap = Mock(return_value=True)
        g = GuardedDispatcher(Mock(return_value=fresh), tap, lambda: 10.2, lambda: False)
        sent = g(Action('target', 'enemy:1', 'm:turn:1:target'), frame(10.0, PLAN))
        return g, sent, tap

    def test_unknown_uid_same_slot_same_hp_is_accepted(self):
        g, sent, tap = self.run_guard([('u1', .98), (None, .67), ('u3', .98), ('u4', .99)])
        self.assertNotEqual(g.last_rejection, 'target_identity_changed')
        self.assertEqual(getattr(g, 'identity_flicker_accepted', 0), 1)

    def test_new_uid_same_slot_same_hp_is_accepted(self):
        g, sent, tap = self.run_guard([('u1', .98), ('u5', .66), ('u3', .98), ('u4', .99)])
        self.assertNotEqual(g.last_rejection, 'target_identity_changed')

    def test_enemy_count_changed_is_rejected(self):
        g, sent, tap = self.run_guard([('u1', .98), ('u3', .98), ('u4', .99)])
        self.assertEqual(g.last_rejection, 'target_identity_changed'); tap.assert_not_called()

    def test_planned_uid_on_another_slot_is_rejected(self):
        g, sent, tap = self.run_guard([('u2', .67), ('u1', .98), ('u3', .98), ('u4', .99)])
        self.assertEqual(g.last_rejection, 'target_identity_changed'); tap.assert_not_called()

    def test_hp_changed_is_rejected(self):
        g, sent, tap = self.run_guard([('u1', .98), (None, .40), ('u3', .98), ('u4', .99)])
        self.assertEqual(g.last_rejection, 'target_identity_changed'); tap.assert_not_called()


if __name__ == '__main__':
    unittest.main()
