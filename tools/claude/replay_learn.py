"""Automatic replay learning every 100 recorded matches (2026-11-29 22:55, user: 세 계정 동시에 돌려서 100개 모이면 분석).

Called by replay_watch.py after each recorded match (any account). When the number of good recordings
(replay-focus.jsonl, layout_ok) has grown by >= STEP since the last run, one process (lock file) runs:
  analyze_replay_rec.py   -> data-runtime/replay-actions.jsonl (who used which skill on whom, new CC)
  replay_target_pref.py   -> data-reference/replay-target-pref.json (threat prior, read live by rta_local.threat)
  analyze_replay_drafts.py-> data-reference/replay-ban-pref.json (ban preference, read live by DraftPolicy.ban)
and appends a summary to docs/replay-learn-log.md (date, counts, CC on focus / other, engine agreement, top changes).
The engine reads both data files by mtime, so no manager restart is needed.
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/replay_learn.py [--force]
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / '.venv/Scripts/python.exe')
STEP = 30   # 2026-12-02 design 34 §7: ML cycle every 30 recordings (was 100)
STATE = ROOT / 'data-runtime/replay-learn-state.json'
LOCK = ROOT / 'data-runtime/replay-learn.lock'


def good():
    p = ROOT / 'data-runtime/replay-focus.jsonl'
    return sum(1 for l in p.read_text(encoding='utf8').splitlines() if '"layout_ok": true' in l) if p.exists() else 0


def main(force=False):
    n = good()
    st = json.loads(STATE.read_text(encoding='utf8')) if STATE.exists() else {'last': 60}   # 60 analysed on 11-29 20:15
    if not force and n - st.get('last', 0) < STEP:
        return False
    try:
        fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if time.time() - LOCK.stat().st_mtime < 3600:
            return False
        LOCK.unlink(missing_ok=True)
        fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.close(fd)
    try:
        out = {}
        # 2026-11-30 16:50: + replay_winner_diff.py (what winners decide differently from losers, paired per match)
        # 2026-11-30 17:15: + replay_draft_winner.py (does the draft engine rate the winning team higher)
        for script in ('analyze_replay_rec.py', 'replay_target_pref.py', 'analyze_replay_drafts.py', 'replay_winner_diff.py',
                       'replay_draft_winner.py'):
            r = subprocess.run([PY, '-X', 'utf8', str(ROOT / 'tools/claude' / script)], cwd=str(ROOT),
                               capture_output=True, text=True, encoding='utf8', errors='replace', timeout=3600)
            out[script] = (r.stdout or '')[-1500:] + ((r.stderr or '')[-500:] if r.returncode else '')
        # 2026-12-02 design 34 §7: extract ML records, delete verified recordings, retrain, refresh the live skill policy
        r = subprocess.run([PY, '-X', 'utf8', str(ROOT / 'tools/ml/loop.py'), '--no-analyze'], cwd=str(ROOT),
                           capture_output=True, text=True, encoding='utf8', errors='replace', timeout=7200)
        out['tools/ml/loop.py'] = (r.stdout or '')[-800:] + ((r.stderr or '')[-500:] if r.returncode else '')
        st = {'last': n, 'at': time.strftime('%Y-%m-%d %H:%M')}
        STATE.write_text(json.dumps(st), encoding='utf8')
        log = ROOT / 'docs/replay-learn-log.md'
        with open(log, 'a', encoding='utf8') as fh:
            if log.stat().st_size == 0:
                fh.write('# 리플레이 자동 학습 기록 (100경기마다, tools/claude/replay_learn.py)\n')
            fh.write('\n## %s — 녹화 %d경기\n' % (st['at'], n))
            for script, text in out.items():
                fh.write('### %s\n```\n%s\n```\n' % (script, text.strip()))
        print(time.strftime('%H:%M:%S'), 'replay learn done at', n, flush=True)
        return True
    finally:
        LOCK.unlink(missing_ok=True)


if __name__ == '__main__':
    main('--force' in sys.argv)
