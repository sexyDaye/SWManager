"""User 2026-11-12: exploration (Chaos Beast 5, 8 h) on every account, with its
remaining time shown. The in-game timer does NOT run during a repeat battle, so
the remaining seconds are only counted down while no repeat battle runs.
Checks are escalated when the time is unknown, stale or overdue, but never
interrupt Arena, World Arena, a user activity or a user dungeon change."""
import time
import unittest
from unittest.mock import patch
from swmanager.vision import Observation
from swmanager.reports import exploration_chip, resource_chips
import test_safety as fixture

HOUR = 3600


class Base(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.account['exploration'] = {'target': 'chaos5', 'recharge_enabled': True}
        self.c = self.w.exploration_cycle

    def home(self, **facts):
        return Observation('dungeon_home', {'menu': 'basic', 'facility_button': [588, 362], **facts}, {})


class TimerTests(Base):
    def test_timer_runs_only_without_a_repeat_battle(self):
        self.c.set_timer(running=True, remaining=8 * HOUR, read_at=1000, repeat=False)
        self.c.timer()['flow_at'] = 1000
        self.c.account_time(self.home(), now=1000 + HOUR)                     # idle village: runs
        self.assertEqual(self.c.timer()['remaining'], 7 * HOUR)
        self.c.account_time(Observation('running', {}, {}), now=1000 + HOUR)  # repeat starts
        self.c.account_time(Observation('running', {}, {}), now=1000 + 3 * HOUR)
        self.assertEqual(self.c.timer()['remaining'], 7 * HOUR)               # frozen for 2 h
        self.c.account_time(Observation('arena_lobby', {}, {}), now=1000 + 4 * HOUR)
        self.assertEqual(self.c.timer()['remaining'], 7 * HOUR)               # unknown screen keeps 'repeat'
        self.c.account_time(Observation('finished', {}, {}), now=1000 + 4 * HOUR)
        self.c.account_time(self.home(), now=1000 + 5 * HOUR)
        self.assertEqual(self.c.timer()['remaining'], 6 * HOUR)               # runs again after the repeat
        self.c.account_time(self.home(battle_button=[1, 2]), now=1000 + 5 * HOUR)
        self.c.account_time(self.home(battle_button=[1, 2]), now=1000 + 6 * HOUR)
        self.assertEqual(self.c.timer()['remaining'], 6 * HOUR)               # folded repeat battle: frozen

    def test_timer_never_goes_negative_and_survives_restart(self):
        self.c.set_timer(running=True, remaining=60, read_at=1000, repeat=False)
        self.c.timer()['flow_at'] = 1000
        self.c.account_time(self.home(), now=2000)
        self.assertEqual(self.c.timer()['remaining'], 0)
        saved = self.w.store.flag(self.w.id, 'exploration_timer')
        self.assertEqual(saved['remaining'], 0)                               # persisted at zero

    def test_chip_text(self):
        now = 10_000
        self.assertEqual(exploration_chip({'running': True, 'remaining': 3 * HOUR + 720, 'read_at': now}, now)[2], '3:12 남음')
        self.assertEqual(exploration_chip({'running': True, 'remaining': 3 * HOUR + 720, 'read_at': now, 'repeat': True}, now)[2], '3:12 정지')
        self.assertEqual(exploration_chip({'complete': True}, now)[2], '완료')
        self.assertEqual(exploration_chip({'running': True, 'remaining': 0, 'read_at': now}, now)[2], '완료 확인 중')
        self.assertEqual(exploration_chip({'running': True, 'remaining': None}, now)[2], '진행 중')
        self.assertEqual(exploration_chip({}, now)[2:], ('확인 전', True))
        self.assertTrue(exploration_chip({'running': True, 'remaining': HOUR, 'read_at': now - 3 * HOUR}, now)[3])  # stale

    def test_status_keeps_the_exploration_task_and_adds_the_timer(self):
        s = self.w.status()
        self.assertIn('exploration', s)                                       # task dict, used by reports
        self.assertIn('exploration_timer', s)
        self.assertEqual([c[0] for c in resource_chips(s)][-1], 'exploration')


class UrgencyTests(Base):
    def test_urgency(self):
        now = time.time()
        self.assertEqual(self.c.probe_urgency(now), 'urgent')                 # never read
        self.c.set_timer(running=True, remaining=HOUR, read_at=now)
        self.assertIsNone(self.c.probe_urgency(now))                          # known and fresh
        self.assertEqual(self.c.probe_urgency(now + 2 * HOUR + 1), 'urgent')  # stale reading
        self.c.set_timer(running=True, remaining=0, read_at=now)
        self.assertEqual(self.c.probe_urgency(now), 'urgent')                 # overdue, no COMPLETE seen
        self.c.set_timer(running=True, remaining=None, read_at=0, ocr_failed_at=now)
        self.assertEqual(self.c.probe_urgency(now + 60), 'wait')              # unreadable: 30 min pause
        self.assertEqual(self.c.probe_urgency(now + 1801), 'urgent')
        self.c.set_timer(complete=True)
        self.assertIsNone(self.c.probe_urgency(now))                          # COMPLETE path owns it

    def test_gating(self):
        home = self.home()
        self.assertTrue(self.c.idle_probe_due(home, True, False))
        self.assertFalse(self.c.idle_probe_due(home, False, False))           # not a chaos5 account
        self.w.store.flag(self.w.id, 'exploration_probe_at', time.time())
        self.assertFalse(self.c.idle_probe_due(home, True, False))            # 5-minute spacing
        self.w.store.flag(self.w.id, 'exploration_probe_at', 0)
        self.w.arena_cycle.phase = 'drain'
        self.assertFalse(self.c.idle_probe_due(home, True, False))            # Arena running
        self.w.arena_cycle.phase = ''
        self.w.remote_ticket = {'id': 'x', 'action': 'dungeon:dragon', 'phase': 'requested', 'expires': 1e12}
        self.assertFalse(self.c.idle_probe_due(home, True, True))             # user dungeon change
        self.w.remote_ticket = {'id': 'initial-a1', 'action': 'dungeon:death', 'initial': True,
                                'phase': 'requested', 'expires': 1e12}
        self.assertTrue(self.c.idle_probe_due(home, True, True))              # return after an Arena check
        self.w.remote_ticket = None
        self.c.set_timer(running=True, remaining=HOUR, read_at=time.time())
        self.assertFalse(self.c.idle_probe_due(home, True, False))            # time known: no reopening


class FlowTests(Base):
    def frame(self, state, facts=None, now=0):
        self.f.rec.observation = Observation(state, facts or {}, {})
        self.w.tick(now); self.w.tick(now + .1)

    def test_probe_opens_reads_time_and_folds(self):
        self.w.rec.profile['actions']['select_battle_facility'] = [4, 5]
        self.frame('dungeon_home', {'menu': 'basic', 'facility_button': [588, 362]}, 0)
        self.assertTrue(self.c.active and self.c.task.get('probe'))
        self.assertEqual(self.w.last_action, 'select_battle_facility')
        with patch.object(type(self.c), 'read_remaining', return_value={'remaining_seconds': 5 * HOUR + 600}):
            self.frame('exploration_running', {'xy': [934, 80]}, 10)
        self.assertEqual(self.w.last_action, 'fold_exploration_running')
        timer = self.c.timer()
        self.assertEqual((timer['running'], timer['source']), (True, 'ocr'))
        self.assertAlmostEqual(timer['remaining'], 5 * HOUR + 600, delta=5)    # minus the seconds since reading

    def test_unreadable_time_is_retried_then_not_reopened_for_thirty_minutes(self):
        self.c.begin(); self.c.task['probe'] = True
        reads = []
        with patch.object(type(self.c), 'read_remaining', side_effect=lambda image: reads.append(1)):
            for n in range(3):
                self.c.task['remaining_last_at'] = 0                         # one second has passed
                self.frame('exploration_running', {'xy': [934, 80]}, 10 + n)
        self.assertEqual(len(reads), 3)                                     # three settled-frame attempts
        self.assertEqual(self.w.last_action, 'fold_exploration_running')
        self.assertEqual(self.c.probe_urgency(), 'wait')

    def test_a_window_still_opening_is_read_again(self):
        self.c.begin(); self.c.task['probe'] = True
        answers = iter([None, {'remaining_seconds': 26931}])
        with patch.object(type(self.c), 'read_remaining', side_effect=lambda image: next(answers)):
            self.frame('exploration_running', {'xy': [934, 80]}, 10)
            self.assertNotEqual(self.w.last_action, 'fold_exploration_running')  # first read failed: wait
            self.c.task['remaining_last_at'] = 0
            self.frame('exploration_running', {'xy': [934, 80]}, 12)
        self.assertEqual(self.w.last_action, 'fold_exploration_running')
        self.assertEqual(self.c.timer()['source'], 'ocr')

    def test_complete_marker_is_recorded_even_during_an_arena_check(self):
        self.w.arena_cycle.phase = 'probe'
        self.c.tick(self.home(exploration_complete=True, exploration_complete_xy=[624, 357]), 0)
        self.assertTrue(self.c.timer().get('complete'))


if __name__ == '__main__':
    unittest.main()


class TimerOcrTests(unittest.TestCase):
    """2026-11-12: '08:00:00' followed by '사용 에너지 0' was never parsed."""
    def test_parse_keeps_the_timer_separate_from_the_next_value(self):
        from swmanager.tower_text import parse
        self.assertEqual(parse('탐색 전투 상황 남은 전투 시간 사용 에너지 08:00:00 0 탐색 전투 종료 후', 'exploration_running'),
                         {'remaining_seconds': 28800})
        self.assertEqual(parse('탐색 전투 상황 남은 전투 시간 05:12:09 37 회', 'exploration_running'),
                         {'remaining_seconds': 18729})
        self.assertIsNone(parse('탐색 전투 결과 탐색 전투가 종료되었습니다 07:54:03', 'exploration_running'))

    def test_real_running_window(self):
        import os
        from pathlib import Path
        from PIL import Image
        from swmanager.exploration import ExplorationCycle
        path = Path(__file__).resolve().parents[1] / 'qa-native/scout-20261104/running.png'
        if os.name != 'nt' or not path.exists():
            self.skipTest('Windows OCR and the captured window are required')
        self.assertEqual(ExplorationCycle.read_remaining(None, Image.open(path).convert('RGB')),
                         {'remaining_seconds': 28800})
