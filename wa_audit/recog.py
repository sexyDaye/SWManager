"""Recognition-problem events of all accounts (design 31; user: 다에·희옥 인식률 문제상황을 로그로).

Reads runtime.log incrementally (no input to the game) and writes wa_audit/logs/recog/<account>/<day>.jsonl.
Rare stops also save one read-only screenshot (adb screencap) per account every 2 minutes at most.
A finished World Arena match adds frame-level anomalies from its matchlog (enemy count, unidentified, HP jumps).
"""
import json
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

try:
    from wa_audit.common import ROOT, OUT, MATCHLOG, ACCOUNT_KO, load_jsonl, append_jsonl, day, stamp, name
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from wa_audit.common import ROOT, OUT, MATCHLOG, ACCOUNT_KO, load_jsonl, append_jsonl, day, stamp, name

# (kind, regex, severity, screenshot?)  first match wins
RULES = [
    ('worker_error', re.compile(r'worker error \(state=(\S+)\)'), 'high', True),
    ('paused', re.compile(r'paused: (?!user_pause|windows_emergency_stop|global_emergency_stop)(\S+)'), 'high', True),
    ('stall', re.compile(r'world_arena stalled=(\w+)'), 'mid', False),
    ('guard_reject', re.compile(r'RTA guard rejected (\w+): (\w+)'), 'low', False),
    ('frame_expired', re.compile(r'frame_expired frame_age=([\d.]+)'), 'mid', False),
    ('target_dropped', re.compile(r'enemy target (\S+) at (.*) dropped'), 'mid', False),
    ('first_turn_hp', re.compile(r'first-turn enemy hp ([\d.]+) read as full'), 'mid', False),
    ('filter_failed', re.compile(r'(stable bar filter failed|ally bar memory failed|banner watch frame failed|fast OCR failed|'
                                 r'pool edge origin failed|arena auto-off fallback failed|off-slot target check failed|'
                                 r'enemy identification failed|ally status read failed|match review failed)'), 'high', False),
    ('banner_miss', re.compile(r'skill banner box=\S+ reads=\[[^\]]*\] match=None'), 'info', False),
    ('position_unknown', re.compile(r'enemy positions: (layout None|banned slot unknown)'), 'mid', False),
    ('capture_fallback', re.compile(r'(using ADB capture|renderer/ADB frame mismatch)'), 'mid', False),
    ('entry_problem', re.compile(r'(world_arena_entry_\w+|entry_unacknowledged|screen_facts_unverified)'), 'mid', True),
    ('unresolved_op', re.compile(r'(이전 구매·판매 결과 확인 필요|stale sale retained)'), 'mid', False),
    ('exception', re.compile(r'Traceback \(most recent call last\)'), 'high', False),
]
UNKNOWN = re.compile(r'observed=unknown ')
SHOT_EVERY = 120.0
UNKNOWN_RUN = 8            # consecutive 'observed=unknown' lines of one account -> one event


def _config():
    try:
        return json.loads((ROOT / 'manager-config.json').read_text(encoding='utf8'))
    except Exception:
        return {}


class Recog:
    def __init__(self, shots=True):
        cfg = _config()
        self.adb = cfg.get('adb_executable')
        self.serial = {a.get('id'): a.get('serial') for a in cfg.get('accounts', [])}
        self.shots = shots
        self.last_shot = defaultdict(float)
        self.unknown_run = Counter()

    def screenshot(self, account, kind, ts):
        if not self.shots or not self.adb or account not in self.serial or ts - self.last_shot[account] < SHOT_EVERY:
            return None
        if time.time() - ts > 30:                     # an old line (backfill): the screen has moved on
            return None
        self.last_shot[account] = ts
        folder = OUT / 'recog' / account / 'shots' / day(ts)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / ('%s_%s.png' % (time.strftime('%H%M%S', time.localtime(ts)), kind))
        try:
            with open(path, 'wb') as fh:
                subprocess.run([self.adb, '-s', self.serial[account], 'exec-out', 'screencap', '-p'], stdout=fh,
                               stderr=subprocess.DEVNULL, timeout=8, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return str(path.relative_to(OUT))
        except Exception:
            return None

    def feed(self, entries):
        """entries: (offset, epoch, level, account, message). Returns event dicts (also written per account/day)."""
        events = []
        for _off, ts, level, account, msg in entries:
            if account is None:
                if level in ('ERROR', 'CRITICAL'):
                    events.append({'at': ts, 'account': 'manager', 'kind': 'manager_error', 'severity': 'high', 'detail': msg[:300]})
                continue
            if UNKNOWN.search(msg):
                self.unknown_run[account] += 1
                if self.unknown_run[account] == UNKNOWN_RUN:
                    ev = {'at': ts, 'account': account, 'kind': 'unknown_screen_run', 'severity': 'mid',
                          'detail': '%d consecutive unknown observations' % UNKNOWN_RUN}
                    ev['shot'] = self.screenshot(account, 'unknown', ts)
                    events.append(ev)
                continue
            if 'observed=' in msg:
                self.unknown_run[account] = 0
            for kind, rx, severity, shot in RULES:
                m = rx.search(msg)
                if not m:
                    continue
                ev = {'at': ts, 'account': account, 'kind': kind, 'severity': severity,
                      'detail': list(m.groups()) if m.groups() else msg[:200]}
                if kind in ('exception', 'worker_error', 'filter_failed'):
                    ev['message'] = msg[:1500]
                if shot:
                    ev['shot'] = self.screenshot(account, kind, ts)
                events.append(ev)
                break
        by_file = defaultdict(list)
        for ev in events:
            by_file[(ev['account'], day(ev['at']))].append({**ev, 'time': stamp(ev['at'])})
        for (account, d), rows in by_file.items():
            append_jsonl(OUT / 'recog' / account / (d + '.jsonl'), rows)
        return events


def match_anomalies(match):
    """Frame-level recognition anomalies of one finished World Arena match (any account)."""
    rows = load_jsonl(MATCHLOG / (match + '.jsonl'))
    snaps = [r for r in rows if 'enemies' in r]
    if not snaps:
        return None
    account = next((r.get('account') for r in rows if r.get('account')), None)
    out = {'match': match, 'account': account, 'day': day(snaps[0].get('at') or time.time()), 'snapshots': len(snaps),
           'enemy_count': Counter(), 'unidentified_rows': 0, 'hp_jumps': [], 'ally_rows': Counter(), 'names_none': 0}
    last = {}
    for s in snaps:
        enemies = s.get('enemies') or []
        out['enemy_count'][len(enemies)] += 1
        out['ally_rows'][len(s.get('allies') or [])] += 1
        healed = {e.get('uid') for e in s.get('events') or [] if e.get('kind') == 'enemy_buff_gained'}
        for e in enemies:
            if not e.get('cid'):
                out['unidentified_rows'] += 1
            if not e.get('name_ko'):
                out['names_none'] += 1
            uid, hp = e.get('uid'), e.get('hp')
            if uid in last and isinstance(hp, (int, float)) and hp - last[uid] >= .4 and uid not in healed:
                out['hp_jumps'].append({'turn': s.get('turn'), 'enemy': e.get('name_ko') or name(e.get('cid')),
                                        'from': round(last[uid], 2), 'to': round(hp, 2)})
            if isinstance(hp, (int, float)):
                last[uid] = hp
    out['enemy_count'] = dict(out['enemy_count'])
    out['ally_rows'] = dict(out['ally_rows'])
    out['problem'] = bool(out['unidentified_rows'] or out['hp_jumps'] or set(out['enemy_count']) - {4, 3, 2, 1}
                          or out['enemy_count'].get(5))
    if account:
        append_jsonl(OUT / 'recog' / account / (out['day'] + '.jsonl'),
                     [{'at': snaps[-1].get('at'), 'time': stamp(snaps[-1].get('at')), 'account': account,
                       'kind': 'wa_match_frames', 'severity': 'mid' if out['problem'] else 'info', 'detail': out}])
    return out


def summary(d):
    """Counts per account and kind for one day -> logs/recog/summary-<day>.md (regenerated)."""
    lines = ['# 인식 문제 요약 %s' % d, '']
    for account in ('account1', 'account3', 'account2', 'manager'):
        rows = load_jsonl(OUT / 'recog' / account / (d + '.jsonl'))
        if not rows:
            continue
        c = Counter(r['kind'] for r in rows)
        detail = Counter()
        for r in rows:
            if r['kind'] in ('guard_reject', 'stall', 'paused', 'filter_failed', 'entry_problem'):
                detail['%s:%s' % (r['kind'], ':'.join(map(str, r['detail'])) if isinstance(r['detail'], list) else r['detail'])] += 1
        lines.append('## %s (%s)' % (ACCOUNT_KO.get(account, account), account))
        lines.append('- 종류별: ' + ', '.join('%s %d' % kv for kv in c.most_common()))
        for k, n in detail.most_common(12):
            lines.append('  - %s ×%d' % (k, n))
        frames = [r['detail'] for r in rows if r['kind'] == 'wa_match_frames' and r['detail'].get('problem')]
        for f in frames[-10:]:
            lines.append('  - 판 %s: 적 수 %s, 미식별 %d행, 체력 급등 %d건' % (
                f['match'][:8], f['enemy_count'], f['unidentified_rows'], len(f['hp_jumps'])))
        shots = [r for r in rows if r.get('shot')]
        for r in shots[-8:]:
            lines.append('  - 화면 %s %s → %s' % (r['time'], r['kind'], r['shot']))
        lines.append('')
    path = OUT / 'recog' / ('summary-%s.md' % d)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n', encoding='utf8')
    return path


if __name__ == '__main__':
    import argparse
    from wa_audit.common import read_log
    ap = argparse.ArgumentParser(description='recognition problem scan of runtime.log for a day')
    ap.add_argument('--day', default=time.strftime('%Y-%m-%d'))
    a = ap.parse_args()
    since = time.mktime(time.strptime(a.day, '%Y-%m-%d'))
    for account in ('account1', 'account2', 'account3', 'manager'):
        p = OUT / 'recog' / account / (a.day + '.jsonl')
        if p.exists():
            p.unlink()                                    # rebuilding the day
    Recog(shots=False).feed(read_log(since=since, until=since + 86400))
    for path in MATCHLOG.glob('*.jsonl'):
        if day(path.stat().st_mtime) == a.day:
            match_anomalies(path.stem)
    print(summary(a.day))
