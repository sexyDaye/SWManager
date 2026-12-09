"""Daily log files and daily summary (2026-12-09, design 38)."""
import tempfile
import unittest
from pathlib import Path

from swmanager import log_archive as la

LINES = """2026-12-07 23:59:58,001 INFO account1 observed=dungeon_home
2026-12-08 00:00:01,002 WARNING account2 paused: unknown_screen_persisted
Traceback (most recent call last):
  File "x.py", line 1
2026-12-08 10:00:00,003 INFO account1 banner watch started (20 fps)
2026-12-09 01:02:03,004 WARNING account3 paused: transition_timeout
2026-12-09 01:12:03,005 WARNING account3 stall recovery: paused transition_timeout 10 min -> restart game
2026-12-09 02:00:00,006 ERROR account1 relogin failed 12345
"""


class Archive(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp())
        (self.data / 'runtime.log').write_bytes(LINES.encode())

    def test_earlier_days_move_today_stays(self):
        self.assertEqual(la.archive(self.data, today='2026-12-09'), ['2026-12-07', '2026-12-08'])
        today = (self.data / 'runtime.log').read_text()
        self.assertTrue(today.startswith('2026-12-09 01:02:03'))
        self.assertEqual(today.count('\n'), 3)
        day8 = (self.data / 'logs/runtime-2026-12-08.log').read_text()
        self.assertIn('Traceback', day8)                     # continuation lines follow their day
        self.assertEqual(la.archive(self.data, today='2026-12-09'), [])   # second start: nothing to do

    def test_summary(self):
        la.archive(self.data, today='2026-12-09')
        text = la.summarize(self.data, '2026-12-08').read_text(encoding='utf-8')
        self.assertIn('account2 `unknown_screen_persisted` ×1', text)
        self.assertIn('관리자 시작 1번', text)
        text = la.summarize(self.data, '2026-12-09', self.data / 'runtime.log').read_text(encoding='utf-8')
        self.assertIn('account3 `transition_timeout` ×1 — 01:02:03', text)
        self.assertIn('stall recovery', text)
        self.assertIn('×1 ERROR accountN relogin failed N', text)


if __name__ == '__main__':
    unittest.main()
