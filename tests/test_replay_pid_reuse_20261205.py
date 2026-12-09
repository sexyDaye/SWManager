"""2026-12-05 09:41 (모든 계정): PC 재기동 뒤 지난 수집의 pid(5600)를 svchost가 쓰고 있어 희옥 수집 시작이
'이미 진행 중'으로 거절됐다. pid가 살아 있어도 그 계정의 replay_study_run.py 프로세스일 때만 실행 중으로 본다.
subprocess만 흉내 — 실제 프로세스·data-runtime은 건드리지 않는다."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from swmanager import replay_study  # noqa: E402


def fake_run(tasklist_line, cmdline, cim_rc=0):
    def run(args, **kw):
        if args[0] == 'tasklist':
            return SimpleNamespace(stdout=tasklist_line.encode('mbcs' if sys.platform == 'win32' else 'utf8'), returncode=0)
        return SimpleNamespace(stdout=(cmdline or '').encode('utf-8'), returncode=cim_rc)
    return run


RUN3 = r'C:\x\.venv\Scripts\python.exe -X utf8 -u C:\x\tools\claude\replay_study_run.py account3 1000 red3'


class PidReuse(unittest.TestCase):
    def alive(self, line, cmd, account, rc=0):
        with patch.object(replay_study.subprocess, 'run', side_effect=fake_run(line, cmd, rc)):
            return replay_study._alive(5600, account)

    def test_pid_taken_by_another_program_is_not_a_run(self):
        self.assertFalse(self.alive('svchost.exe   5600 Services   0   12,000 K', None, 'account3'))

    def test_python_of_another_account_or_program_is_not_this_run(self):
        line = 'python.exe   5600 Console   1   80,000 K'
        self.assertFalse(self.alive(line, RUN3.replace('account3', 'account1'), 'account3'))
        self.assertFalse(self.alive(line, r'C:\x\.venv\Scripts\python.exe -X utf8 main.py', 'account3'))

    def test_this_accounts_run_is_alive(self):
        self.assertTrue(self.alive('python.exe   5600 Console   1   80,000 K', RUN3, 'account3'))

    def test_unreadable_command_line_keeps_old_answer(self):
        # 명령줄을 못 읽으면 예전처럼 살아 있다고 봄(중복 수집을 만들지 않음)
        self.assertTrue(self.alive('python.exe   5600 Console   1   80,000 K', '', 'account3', rc=1))

    def test_dead_pid(self):
        self.assertFalse(self.alive('정보: 지정된 조건에 맞는 작업이 실행되고 있지 않습니다.', None, 'account3'))

    def test_start_is_not_blocked_by_a_reused_pid(self):
        st = {'state': 'recording', 'pid': 5600, 'detail': '녹화 중'}
        with patch.object(replay_study, '_state', return_value=st), \
                patch.object(replay_study, '_process_running', return_value=False), \
                patch.object(replay_study.subprocess, 'run', side_effect=fake_run('svchost.exe 5600 Services 0 1 K', None)):
            for a in ('account1', 'account2', 'account3'):
                self.assertFalse(replay_study.running(a), a)


if __name__ == '__main__':
    unittest.main()
