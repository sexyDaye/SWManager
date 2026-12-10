"""Why is an account not moving? (design 42, 2026-12-10) -- run this BEFORE searching the logs.

Usage:  .venv/Scripts/python.exe -X utf8 tools/claude/why_stuck.py [account3] [--all]  (--all: every ledger flag)
Prints, per account: the manager's diagnosis snapshot (data-runtime/diagnose.json, written every 30 s by the
stuck-watch thread), today's non-empty ledger flags, the identity-rotation row and the last warnings of the
runtime log. Reads only; changes nothing.
"""
import json
import sqlite3
import sys
import time
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data-runtime'
args = [a for a in sys.argv[1:] if not a.startswith('--')]
only = args[0] if args else None
all_flags = '--all' in sys.argv
# Flags that hold or steer an account; the rest (snapshots, probes) only with --all.
KEY_FLAGS = {'manual_pause', 'dungeon_change_pending', 'energy_hold', 'morning_routine', 'user_dungeon_priority',
             'exploration_return_world', 'world_boss_return_world', 'blessing_mode', 'dungeon'}


def load(name):
    try:
        return json.loads((DATA / name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


snap = load('diagnose.json')
age = time.time() - snap.get('at', 0)
print('diagnose.json %s (%s)' % (snap.get('time', '없음'), '%.0fs 전' % age if snap else '관리자 v1.4.0 이상 필요'))
if snap and age > 120:
    print('  !! 스냅샷이 오래됨: 관리자가 멈췄거나 꺼져 있음')

flags = {}
try:
    with sqlite3.connect(DATA / 'ledger.sqlite3', timeout=5) as db:
        for account, name, value in db.execute('select account,name,value from account_flags'):
            if value in (None, 'null', 'false', '0', '""', '{}', '[]'):
                continue
            flags.setdefault(account.split('#')[0], []).append((account, name, value))
except sqlite3.Error as exc:
    print('ledger 읽기 실패:', exc)

log = deque(maxlen=4000)
try:
    with open(DATA / 'runtime.log', encoding='utf-8', errors='replace') as fh:
        log.extend(fh)
except OSError:
    pass

for account, view in sorted((snap.get('accounts') or {}).items()):
    if only and account != only:
        continue
    print('\n== %s %s [%s]' % (account, view.get('name'), view.get('identity')))
    if view.get('stuck'):
        print('  막힘:', ' / '.join(view['stuck']))
    busy = [k for k in ('remote', 'activity', 'arena', 'routine') if view.get(k)]
    busy += [k for k in ('dimension', 'world_boss', 'tower', 'operation') if view.get(k)]
    wa = view.get('world_arena') or {}
    if wa.get('active'):
        busy.append('world_arena(%s%s)' % (wa.get('phase'), ', no_more' if wa.get('no_more') else ''))
    print('  화면 %s(x%s) · 정지 %s · 작업 %s · 마지막 입력 %s분 전 · 화면 %s초 전' % (
        view.get('state'), view.get('streak'),
        ('예: %s%s' % (view.get('reason'), ' (수동)' if view.get('manual_pause') else '')) if view.get('paused') else '아니오',
        ', '.join('%s=%s' % (k, view.get(k)) if k in ('remote', 'activity', 'arena', 'routine') else k for k in busy) or '없음',
        view.get('last_input_min'), view.get('last_frame_s')))
    if view.get('remote'):
        print('  원격 요청 %s%s · 기다리는 화면 %s' % (view['remote'], ' (자동 첫 진입)' if view.get('remote_initial') else '',
                                              view.get('expected')))
    rot = view.get('rotation')
    if rot:
        print('  교대: 지금 %s %s분째 · 보류 %s%s · 사용자 요청 %s' % (
            rot.get('current'), rot.get('since_min'), rot.get('held') or '없음',
            ' (%s분)' % rot.get('held_min') if rot.get('held') else '', rot.get('user_request') or '없음'))
    for scope, name, value in flags.get(account, []):
        if not all_flags and name not in KEY_FLAGS:
            continue
        value = value if len(value) <= 160 else value[:157] + '...'
        print('  flag %s.%s = %s' % (scope, name, value))
    warns = [line.rstrip() for line in log if account in line and (' WARNING ' in line or ' ERROR ' in line)][-4:]
    for line in warns:
        print('  log', line[11:19], line[24:200])

errors = snap.get('errors') or {}
if errors:
    print('\n반복 오류(10분):')
    for key, count in errors.items():
        print('  %d번 %s' % (count, key))
alerts = snap.get('alerts') or []
if alerts:
    print('\n최근 막힘 알림:')
    for a in alerts[-5:]:
        print('  %s %s' % (time.strftime('%H:%M', time.localtime(a['at'])), a['text']))
