"""2026-12-12 칸다소바, Dimension Arena pause/resume (all accounts).

17:59 (user "칸다소바는 아까 멈추랄때 안멈추고 지금왜저래"): the dashboard pause during Dimension Arena became a 'go home
then pause' activity; the fights went on for 10 more minutes and the account stopped as activity_unknown_screen.
18:23 (user "차원아레나 빅토리상태에서 일시정지가 걸려서 재개 눌렀는데 재개를 못하네"): the first fix ended the request
at the pause, which also switched the Dimension Arena screen vision off; the resume met an unknown VICTORY screen.
Now: pause at once, keep the request as 'no more wings'; after a resume close the result, leave, end at the village.
A Dimension Arena screen left without any request is settled the same way on resume."""
import types
import unittest

import test_safety as fixture
from swmanager.vision import Observation

ACCOUNTS = ('account1', 'account2', 'account3')


class PauseDuringDimensionArena(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def worker(self, account):
        w, adb, rec = self.f.worker(account)
        rec.darena = types.SimpleNamespace(enabled=False)
        return w, adb, rec

    def step(self, w, rec, state, facts, now):
        rec.observation = Observation(state, facts, {'verified': True}); w.streak = 2
        return w.dimension_arena.tick(rec.observation, now)

    def test_pause_at_once_then_resume_settles_the_result_and_goes_home_all_accounts(self):
        for account in ACCOUNTS:
            w, adb, rec = self.worker(account)
            request, paused = [], []
            w.start_remote('c1', 'dimension_arena', lambda *a: request.append(a))
            w.dimension_arena.task.update(phase='fight', in_battle=True, fought=3, wins=1)
            w.start_remote('p1', 'pause', lambda *a: paused.append(a))
            self.assertTrue(w.paused.is_set(), account)
            self.assertEqual(w.reason, 'user_pause', account)
            self.assertEqual(self.f.store.flag(w.id, 'manual_pause'), 'user_pause', account)
            self.assertFalse(w.activity.active, account)              # no deferred 'pause' activity
            self.assertEqual((paused[-1][0], paused[-1][1]), ('p1', 'succeeded'), account)
            self.assertTrue(w.dimension_arena.active, account)        # kept: its screens stay readable
            self.assertTrue(w.dimension_arena.task.get('stop_for_activity'), account)
            taps = len(adb.taps)
            rec.observation = Observation('darena_result', {'victory': True}, {'verified': True})
            w.tick(100); w.tick(100.1)
            self.assertEqual(len(adb.taps), taps, account)            # paused: nothing pressed
            # Resume (the in-game fight had ended on VICTORY meanwhile; the pause is hours old).
            w.dimension_arena.task['progress_at'] -= 3600
            rec.observation = Observation('darena_result', {'victory': True}, {'verified': True})
            w.resume()
            self.assertTrue(w.dimension_arena.active, account)
            self.step(w, rec, 'darena_result', {'victory': True}, 200)
            self.assertEqual(w.last_action, 'darena_result_close', account)
            self.assertEqual(w.dimension_arena.task['fought'], 4, account)
            self.step(w, rec, 'darena_lobby', {'darena_wings': 7}, 202)
            self.assertEqual(w.last_action, 'darena_back', account)   # no new fight
            self.assertFalse(self.step(w, rec, 'dungeon_home', {'menu': 'basic'}, 204), account)
            self.assertFalse(w.dimension_arena.active, account)
            self.assertEqual((request[-1][0], request[-1][1]), ('c1', 'cancelled'), account)
            self.assertFalse(w.paused.is_set(), (account, w.reason))
            self.assertNotIn('darena_fight', [h[1] for h in w.history], account)

    def test_leftover_dimension_arena_screen_is_settled_on_resume(self):
        w, adb, rec = self.worker('account3')
        w.pause('user_pause')
        self.assertFalse(w.dimension_arena.active)
        rec.observation = Observation('darena_result', {'victory': True}, {'verified': True})
        w.resume()
        self.assertTrue(w.dimension_arena.active)
        self.assertTrue(w.dimension_arena.task.get('leftover'))
        self.step(w, rec, 'darena_result', {'victory': True}, 10)
        self.assertEqual(w.last_action, 'darena_result_close')
        self.step(w, rec, 'darena_lobby', {'darena_wings': 7}, 12)
        self.assertEqual(w.last_action, 'darena_back')
        self.assertFalse(self.step(w, rec, 'dungeon_home', {'menu': 'basic'}, 14))
        self.assertFalse(w.dimension_arena.active)

    def test_resume_on_an_ordinary_screen_adopts_nothing(self):
        w, adb, rec = self.worker('account1')
        w.pause('user_pause')
        rec.observation = Observation('dungeon_home', {'menu': 'basic'}, {'verified': True})
        w.resume()
        self.assertFalse(w.dimension_arena.active)

    def test_resume_on_the_shared_arena_picker_adopts_nothing_all_accounts(self):
        # 2026-12-17 16:54 희옥: the 3-card picker reads as 'darena_choice'; adopting it deadlocked the World Arena batch.
        for account in ACCOUNTS:
            w, adb, rec = self.worker(account)
            w.pause('user_pause')
            rec.observation = Observation('darena_choice', {'maintenance': False}, {'verified': True})
            w.resume()
            self.assertFalse(w.dimension_arena.active, account)

    def test_pause_without_dimension_arena_keeps_the_old_route(self):
        w, adb, rec = self.worker('account2')
        w.start_remote('p1', 'pause', lambda *a: None)
        self.assertEqual(w.activity.task.get('goal'), 'pause')


if __name__ == '__main__':
    unittest.main()
