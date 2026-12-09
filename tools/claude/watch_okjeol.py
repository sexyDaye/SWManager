"""Live monitor for 옥절 (account2) World Arena: draft, per-turn target vs live threat rank, results, errors.
Prints one condensed line per event (stdout = Monitor events)."""
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]   # project root (tools/claude/watch_okjeol.py)
LOG = ROOT / 'data-runtime' / 'runtime.log'
LIVE = ROOT / 'data-runtime' / 'wa-threat-live-account2.json'
ACC = 'account2'
PAT = re.compile(r'^(\S+ \S+),\d+ (\w+) (.*)$')


def live_rank(target):
    try:
        d = json.loads(LIVE.read_text(encoding='utf8'))
    except Exception:
        return ''
    if time.time() - d.get('at', 0) > 5:
        return ' (위협 파일 오래됨)'
    en = d.get('enemies') or []
    hit = next((e for e in en if e.get('id') == target), None)   # action value = frame id (not the log uid)
    # 2026-11-27: invincible/defend enemies are skipped by the kill order (rule 1) -> the top is the
    # highest threat among hittable ones (the file's rank 1), not an invincible one.
    hittable = [e for e in en if not e.get('invincible')] or en
    top = max(hittable, key=lambda e: e.get('threat') or 0) if hittable else None
    if not hit or not top:
        return ''
    names = [e.get('name_ko') for e in en if e.get('name_ko')]
    dup = ' ⚠같은 몬스터로 중복 식별' if len(names) != len(set(names)) else ''
    # The kill order finishes effective HP <= 30% first (defense break halves HP); the live file has no
    # debuffs, so read them from the latest match-log snapshot.
    eff = hit.get('hp') or 1
    try:
        log = sorted((ROOT / 'data-runtime' / 'wa-matchlog').glob('*.jsonl'), key=lambda p: p.stat().st_mtime)[-1]
        last = json.loads(log.read_text(encoding='utf8').strip().splitlines()[-1])
        row = next((e for e in last.get('enemies') or [] if e.get('name_ko') == hit.get('name_ko') and hit.get('name_ko')
                    and abs((e.get('hp') or 0) - (hit.get('hp') or 0)) < .08), None)
        if row and 'defense_break' in (row.get('debuffs') or ()):
            eff *= .5
    except Exception:
        pass
    flag = '' if hit is top or (top.get('threat', 0) - hit.get('threat', 0)) < 10 or eff <= .3 else ' ⚠최고위협 아님'
    flag += dup
    return ' [대상 위협 %.0f %s·체력 %.0f%% / 최고 %.0f %s]%s' % (
        hit.get('threat') or 0, hit.get('name_ko') or '미식별', 100 * (hit.get('hp') or 0),
        top.get('threat') or 0, top.get('name_ko') or '미식별', flag)


def main():
    with open(LOG, encoding='utf8', errors='replace') as fh:
        fh.seek(0, 2)
        skill = None
        while True:
            line = fh.readline()
            if not line:
                time.sleep(0.3)
                continue
            m = PAT.match(line.rstrip('\n'))
            if not m:
                if 'Traceback' in line:
                    print('[오류] Traceback 발생', flush=True)
                continue
            ts, level, msg = m.groups()
            t = ts[-8:]
            if ACC not in msg and 'match review' not in msg:
                continue
            if level in ('ERROR', 'CRITICAL'):
                print('%s [오류] %s' % (t, msg[:200]), flush=True)
            elif 'world_arena action=' in msg:
                a = re.search(r'action=(\w+) value=(\S+) stage=(\w+)', msg)
                if not a:
                    continue
                kind, val, stage = a.groups()
                if kind in ('pick', 'ban', 'leader', 'queue', 'close_result'):
                    print('%s [%s] %s' % (t, {'pick': '픽', 'ban': '밴', 'leader': '리더', 'queue': '매칭', 'close_result': '결과 닫기'}[kind], val), flush=True)
                elif kind == 'skill':
                    skill = val
                elif kind == 'target':
                    print('%s [턴] 스킬 %s → %s%s' % (t, skill or '?', val, live_rank(val)), flush=True)
                    skill = None
            elif level == 'WARNING' and 'stale_frame' in msg:
                stale = globals().setdefault('_stale', [0])
                stale[0] += 1
                if stale[0] % 10 == 0:
                    print('%s [경고] 화면 프레임 지연 누적 %d회' % (t, stale[0]), flush=True)
            elif level == 'WARNING' and 'guard rejected target' not in msg and 'guard rejected' not in msg:
                print('%s [경고] %s' % (t, msg[:180]), flush=True)
            elif msg.startswith(ACC + ' observed=') or 'dungeon' in msg or 'mailbox' in msg or 'exploration' in msg:
                continue  # 2026-11-27: normal-management lines (result_title evidence etc.) were reported as progress
            elif any(k in msg for k in ('정산', 'result', 'victory', 'defeat', 'stalled', 'paused', 'halt', 'maintenance', 'RTA entry')):
                print('%s [진행] %s' % (t, msg[:180]), flush=True)


if __name__ == '__main__':
    main()
