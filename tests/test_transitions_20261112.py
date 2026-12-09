"""User 2026-11-12: switching dungeon / Arena / World Arena / dimension sometimes
stopped somewhere. Requests from other activity screens go home first, a newer
request replaces the destination, and a sale from the running window continues."""
import unittest
from types import SimpleNamespace
from swmanager.vision import Observation
import test_safety as fixture


class TransitionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        rec = self.w.rec
        rec.profile['size'] = [32, 32]
        for name in ('stop_battle', 'confirm_stop_battle', 'select_dungeon', 'open_cairos',
                     'choose_giant', 'choose_dragon', 'choose_death', 'choose_hard', 'set_repeat_30'):
            rec.profile['actions'][name] = [4, 5]
        rec.navigation = SimpleNamespace(specs={'registered': True})

    def test_dungeon_request_from_arena_lobby_goes_home_first(self):
        self.w.rec.observation = Observation('arena_lobby', {'arena_action': 'arena_rivals', 'arena_xy': [860, 354]}, {})
        done = []
        self.w.start_remote('c1', 'dungeon:dragon', lambda *a: done.append(a))
        self.assertTrue(self.w.activity.active)
        self.assertEqual(self.w.activity.task['goal'], 'dungeon:dragon')
        self.assertEqual(done, [])                                  # not refused

    def test_unknown_screen_is_still_refused(self):
        self.w.rec.observation = Observation('unknown', {}, {})
        with self.assertRaisesRegex(ValueError, '현재 화면을 확인하지 못했습니다'):
            self.w.start_remote('c1', 'dungeon:dragon', lambda *a: None)

    def test_newer_request_replaces_the_destination(self):
        done = []
        self.w.activity.request('first', 'dungeon:dragon', lambda *a: done.append(a))
        self.w.activity.request('second', 'arena', lambda *a: done.append(a))
        self.assertEqual((self.w.activity.task['id'], self.w.activity.task['goal']), ('second', 'arena'))
        self.assertEqual(done[0][:2], ('first', 'cancelled'))

    def test_sale_from_running_window_continues(self):
        self.f.screen('sell_confirm', {'sale_confirmed': True}, 0)
        self.assertEqual(self.w.last_action, 'confirm_sell')
        self.f.screen('running', {}, 3)
        self.assertFalse(self.w.paused.is_set())
        self.assertIsNone(self.w.expected)
        self.assertEqual(self.f.store.unresolved('a1'), [])


if __name__ == '__main__':
    unittest.main()
