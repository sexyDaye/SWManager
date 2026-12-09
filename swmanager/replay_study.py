"""World Arena replay study control (2026-11-29 22:50, user: 카톡이랑 관리자에서 리플레이 수집하는 기능).

Kakao (owner authenticated): '1번 리플레이 수집' / '전체 리플레이 수집' / '… 리플레이 중지' / '… 리플레이 현황'.
Dashboard: per-account and all-account buttons. Each start launches tools/claude/replay_study_run.py for that account
(pause -> replay list -> record every match -> back to the village -> resume). Stop writes
data-runtime/REPLAY_STOP-<account>; the run finishes the current replay, returns and resumes management.
Analysis runs automatically every 100 recordings of all accounts together (tools/claude/replay_learn.py).
Replays only: no battle input, no purchase. Design 09 (2026-11-29 절).
"""
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'tools/claude/replay_study_run.py'
PY = ROOT / '.venv/Scripts/python.exe'
DEFAULT_TARGET = 300
LEARN_STEP = 30   # = tools/claude/replay_learn.py STEP (ML cycle every 30 good recordings)
# 2026-12-02 17:10 user: collect 빨3·빨2·빨1 (희옥 was set to 빨3 by the user). One grade per account.
TIERS = {'account1': 'red2', 'account2': 'red1', 'account3': 'red3'}


def _state(account):
    p = ROOT / 'data-runtime' / ('replay-study-%s.json' % account)
    try:
        return json.loads(p.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {}


def _alive(pid, account=None):
    if not pid:
        return False
    try:
        # 2026-12-03: text=True under -X utf8 failed to decode tasklist's Korean 'no task' line (cp949) in the
        # reader thread (stderr noise, always False). Read bytes and decode leniently.
        out = subprocess.run(['tasklist', '/FI', 'PID eq %d' % int(pid), '/NH'], capture_output=True, timeout=20,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
        words = out.decode('mbcs' if os.name == 'nt' else 'utf8', 'replace').split()
    except Exception:
        return False
    if str(int(pid)) not in words:
        return False
    # 2026-12-05 09:41 (모든 계정): after the PC restart the old run's pid 5600 belonged to svchost, so 희옥's study
    # start said '이미 진행 중' and never started. The pid counts only when it is still this account's run process.
    if not any(w.lower().startswith('python') for w in words):
        return False
    if account is None:
        return True
    cmd = _command_line(pid)
    if cmd is None:
        return True    # could not read the command line: keep the old answer (never start a duplicate run)
    return 'replay_study_run.py' in cmd and (' %s ' % account) in cmd + ' '


def _command_line(pid):
    try:
        out = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                              "(Get-CimInstance Win32_Process -Filter \"ProcessId=%d\").CommandLine" % int(pid)],
                             capture_output=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if out.returncode != 0:
            return None
        return out.stdout.decode('utf-8', 'replace')
    except Exception:
        return None


def _process_running(account):
    """2026-12-02 17:00: a killed run left its pid in the state file and a second launch started a duplicate run for
    the same account. Look for a live replay_study_run.py process of this account by command line."""
    try:
        out = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                              "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | % { $_.CommandLine }"],
                             capture_output=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
        text = out.decode('utf-8', 'replace') if isinstance(out, bytes) else out
        return any('replay_study_run.py' in l and (' %s ' % account) in l + ' ' for l in text.splitlines())
    except Exception:
        return False


def running(account):
    st = _state(account)
    if st.get('state') in ('pausing', 'navigating', 'recording', 'stopping', 'waiting') and _alive(st.get('pid'), account):
        return True
    return _process_running(account)


ACTIVE = ('pausing', 'navigating', 'recording', 'stopping', 'waiting')


def _last_pause_log(account, tail_bytes=4_000_000):
    """Time of the latest '<account> paused: user_pause' line in runtime.log (None if not in the tail)."""
    from datetime import datetime
    try:
        with open(ROOT / 'data-runtime/runtime.log', 'rb') as fh:
            fh.seek(0, 2); fh.seek(max(0, fh.tell() - tail_bytes))
            lines = fh.read().decode('utf8', 'replace').splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if (account + ' paused: user_pause') in line:
            try:
                return datetime.strptime(line[:19], '%Y-%m-%d %H:%M:%S').timestamp()
            except ValueError:
                return None
    return None


def orphan_pause(account):
    """2026-12-03 08:29 (user: '세개 계정 키다 또 멈췄는데'): the study paused all three accounts (23:06-23:27) and the
    PC was shut down at 00:13 while it recorded; its final 'resume' never ran and the morning start kept every account
    in user_pause. Same as 12-02 10:28 (an app update killed the runs, 6 h stop). The pause is the study's own only
    when: its state file still says a run is active, no run process of the account exists, the latest pause/resume
    command of the account is the study's 'pause', and no later user pause was logged after the run's last update.
    Returns the state dict for such an orphaned pause, else None. A pause the user set stays."""
    import sqlite3
    st = _state(account)
    if st.get('state') not in ACTIVE:
        return None
    if _alive(st.get('pid'), account) or _process_running(account):
        return None
    try:
        db = sqlite3.connect(ROOT / 'data-runtime/remote.sqlite3', timeout=5)
        try:
            row = db.execute("SELECT owner,action FROM commands WHERE account=? AND action IN ('pause','resume') "
                             "AND status='succeeded' ORDER BY expires DESC LIMIT 1", (account,)).fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    if not row or row[0] != 'local-replay-study' or row[1] != 'pause':
        return None
    try:
        updated = time.mktime(time.strptime(st.get('updated', ''), '%Y-%m-%d %H:%M:%S'))
    except (TypeError, ValueError):
        return None
    paused_at = _last_pause_log(account)
    if paused_at is not None and paused_at > updated + 60:
        return None   # paused again after the run stopped updating: someone else's pause
    return st


def mark_orphan_stopped(account, st):
    p = ROOT / 'data-runtime' / ('replay-study-%s.json' % account)
    row = dict(st, state='stopped', detail='수집 프로세스 없음(PC 종료·재기동) → 수집 정지 해제·관리 재개',
               updated=time.strftime('%Y-%m-%d %H:%M:%S'))
    tmp = p.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(row, ensure_ascii=False), encoding='utf8'); tmp.replace(p)


def start(account, target=DEFAULT_TARGET, tier=None):
    if running(account):
        return '이미 진행 중 (%s)' % _state(account).get('detail', '')
    (ROOT / 'data-runtime' / ('REPLAY_STOP-%s' % account)).unlink(missing_ok=True)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    log = open(ROOT / 'data-runtime' / ('replay-study-%s.log' % account), 'a', encoding='utf8')
    subprocess.Popen([str(PY), '-X', 'utf8', '-u', str(RUN), account, str(int(target)), tier or TIERS.get(account, 'red3')], cwd=str(ROOT),
                     stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
    name = {'red1': '빨1', 'red2': '빨2', 'red3': '빨3', 'teal3': '심판자 3'}.get(tier or TIERS.get(account, 'red3'), tier)
    return '시작 · 관리 일시정지 → 관전 리플레이(%s) → 모든 경기 녹화 · 최대 %d경기' % (name, target)


def stop(account):
    if not running(account):
        return '진행 중인 수집 없음'
    (ROOT / 'data-runtime' / ('REPLAY_STOP-%s' % account)).write_text(time.strftime('%Y-%m-%d %H:%M:%S'), encoding='utf8')
    return '중지 요청 · 현재 경기 정리 후 마을 복귀 · 관리 재개'


def status_line(account, name=None):
    st = _state(account)
    label = name or account
    if not st:
        return '%s · 리플레이 수집 기록 없음' % label
    alive = running(account)
    return '%s · %s · 오늘 녹화 %s경기%s · %s' % (
        label, {'pausing': '일시정지 대기', 'navigating': '목록 이동', 'recording': '녹화 중', 'stopping': '중지 중',
                'waiting': '새 경기 대기(관리 재개)', 'stopped': '중지', 'done': '완료', 'failed': '실패'}.get(st.get('state'), st.get('state')),
        st.get('recorded', 0), '' if alive or st.get('state') in ('done', 'failed', 'stopped') else ' (프로세스 없음)', st.get('detail', ''))


def learn_line():
    p = ROOT / 'data-runtime/replay-learn-state.json'
    total = 0
    f = ROOT / 'data-runtime/replay-focus.jsonl'
    if f.exists():
        total = sum(1 for l in f.read_text(encoding='utf8').splitlines() if '"layout_ok": true' in l)
    try:
        st = json.loads(p.read_text(encoding='utf8'))
    except (OSError, ValueError):
        st = {'last': 60}
    return '전체 녹화 %d경기 · 마지막 분석 %s경기 (%s) · 다음 분석 %d경기에서' % (
        # 2026-12-03 13:58: the cycle step is tools/claude/replay_learn.py STEP = 30 since 12-02 (this said +100)
        total, st.get('last'), st.get('at', '11-29 20:15'), st.get('last', 60) + LEARN_STEP)
