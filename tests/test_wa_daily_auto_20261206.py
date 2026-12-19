"""2026-12-06 옥절: once-a-day automatic World Arena start (swmanager/wa_daily_auto.py)."""
import tempfile
import threading
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

KST = ZoneInfo('Asia/Seoul')


def worker(wid, account, paused=False, active=False, reached=False, manual=False):
    ev = threading.Event()
    if paused:
        ev.set()
    cycle = types.SimpleNamespace(active=active, task={}, points_target_reached=lambda: reached)
    store = types.SimpleNamespace(flag=lambda a, k: 'explicit_stop' if manual and k == 'manual_pause' else None)
    return types.SimpleNamespace(id=wid, account=account, paused=ev, stop=threading.Event(), world_cycle=cycle,
                                 store=store)


class DailyAuto(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'wa-daily-auto.json'

    def tearDown(self):
        self.dir.cleanup()

    def run_tick(self, workers, at, start=None):
        from swmanager import wa_daily_auto
        manager = types.SimpleNamespace(workers=workers, emergency=threading.Event(), cfg={'data_dir': self.dir.name})
        start = start or mock.Mock(return_value=('ok', '로비 확인 후 진행합니다.'))
        with mock.patch('swmanager.world_arena_controls.start_worker', start):
            return wa_daily_auto.tick(manager, at, self.path), start

    def test_only_opted_in_after_time_once_a_day(self):
        ws = [worker('account1', {}), worker('account2', {'world_arena_daily_auto_from': '09:30'})]
        out, start = self.run_tick(ws, datetime(2026, 12, 7, 9, 0, tzinfo=KST))
        self.assertEqual(out, {});
        start.assert_not_called()
        out, start = self.run_tick(ws, datetime(2026, 12, 7, 9, 31, tzinfo=KST))
        self.assertEqual(list(out), ['account2'])
        start.assert_called_once()
        out, start = self.run_tick(ws, datetime(2026, 12, 7, 15, 0, tzinfo=KST))
        start.assert_not_called()          # the user may stop it later that day; not restarted
        out, start = self.run_tick(ws, datetime(2026, 12, 8, 9, 31, tzinfo=KST))
        start.assert_called_once()         # next day again

    def test_never_resumes_a_paused_or_stopped_account(self):
        acc = {'world_arena_daily_auto_from': '09:30'}
        for w in (worker('account2', acc, paused=True), worker('account2', acc, manual=True),
                  worker('account2', acc, active=True), worker('account2', acc, reached=True)):
            out, start = self.run_tick([w], datetime(2026, 12, 7, 10, 0, tzinfo=KST))
            start.assert_not_called()
            self.assertTrue(out['account2'].startswith('skipped'))

    def test_used_wings_end_the_day(self):
        acc = {'world_arena_daily_auto_from': '09:30'}
        refuse = mock.Mock(side_effect=ValueError('오늘 월드아레나 날개를 모두 사용했습니다 (오늘 30판).'))
        self.run_tick([worker('account2', acc)], datetime(2026, 12, 7, 10, 0, tzinfo=KST), refuse)
        out, start = self.run_tick([worker('account2', acc)], datetime(2026, 12, 7, 23, 0, tzinfo=KST))
        start.assert_not_called()


    def test_entry_failure_before_lobby_is_retried(self):
        """2026-12-19 09:30 옥절: accepted, then the lobby entry halted; the marker said done -> 0 matches all morning."""
        acc = {'world_arena_daily_auto_from': '09:30'}
        w = worker('account2', acc)
        at = datetime(2026, 12, 19, 9, 31, tzinfo=KST)
        with mock.patch('time.time', return_value=1000.0):
            self.run_tick([w], at)
        w.world_cycle.task.update(phase='halted', start_error='현재 화면에서 월드아레나 입장 경로를 확인 중입니다.')
        with mock.patch('time.time', return_value=1060.0):
            out, start = self.run_tick([w], at)
        start.assert_not_called()          # too soon after the accepted start
        for n, t in ((1, 1200.0), (2, 1400.0), (3, 1600.0)):
            with mock.patch('time.time', return_value=t):
                out, start = self.run_tick([w], at)
            start.assert_called_once()
            self.assertTrue(out['account2'].startswith('started'))
        with mock.patch('time.time', return_value=1800.0):
            out, start = self.run_tick([w], at)
        start.assert_not_called()          # at most 3 entry retries a day

    def test_running_batch_is_confirmed_and_never_restarted(self):
        acc = {'world_arena_daily_auto_from': '09:30'}
        w = worker('account2', acc)
        at = datetime(2026, 12, 19, 9, 31, tzinfo=KST)
        with mock.patch('time.time', return_value=1000.0):
            self.run_tick([w], at)
        w.world_cycle.active = True
        with mock.patch('time.time', return_value=1300.0):
            self.run_tick([w], at)
        w.world_cycle.active = False       # the user stopped it later that day
        w.world_cycle.task.update(phase='stopped')
        with mock.patch('time.time', return_value=5000.0):
            out, start = self.run_tick([w], at)
        start.assert_not_called()

    def test_no_wings_entry_error_ends_the_day(self):
        acc = {'world_arena_daily_auto_from': '09:30'}
        w = worker('account2', acc)
        at = datetime(2026, 12, 19, 9, 31, tzinfo=KST)
        with mock.patch('time.time', return_value=1000.0):
            self.run_tick([w], at)
        w.world_cycle.task.update(phase='halted', start_error='월드아레나 날개가 없습니다. 충전하지 않았습니다.')
        with mock.patch('time.time', return_value=2000.0):
            out, start = self.run_tick([w], at)
        start.assert_not_called()


if __name__ == '__main__':
    unittest.main()
