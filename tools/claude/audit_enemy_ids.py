"""Audit enemy identification of every stored World Arena match (2026-11-30 18:00, user: 천 건 이상 분석했는데 이름이
제대로 안 됐다 -> 전수 검수 "Yes, start").

Per match (data-runtime/wa-matchlog/<match>.jsonl, all accounts):
  used      monsters the bot named in battle (enemy rows of the turn snapshots)
  casters   monsters seen casting a skill (enemy_skill_seen events, banner icon match), with counts
  ban_ids   the opponent's five picks as read on the ban screen (draft-reasons 'ban' record, from 11-26)
Flags:
  misread   a monster cast >= 2 skills but was never among `used`             -> confirmed wrong name
  ban_diff  named in battle but not among the opponent's ban-screen picks (our ban excluded) -> suspected
  unnamed   share of enemy rows without a monster id
A match is 'bad' when it has a misread, 'suspect' when it only has ban_diff.
Output: data-runtime/enemy-id-audit.json {match: {...}} and a summary on stdout.
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/audit_enemy_ids.py
"""
import glob
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KB = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']


def name(c):
    return (KB.get(str(c)) or {}).get('name_ko') or (KB.get(str(c)) or {}).get('name') or str(c)


def family(c):
    return str(c)[:-1]


def ban_records():
    out = {}
    for f in sorted(glob.glob(str(ROOT / 'data-runtime/draft-reasons/*.jsonl'))):
        for l in open(f, encoding='utf8'):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get('kind') == 'ban' and r.get('slots') and r.get('match_id') != 'replay':
                # our own ban never fights: drop it from the opponent's fighting picks
                out[r['match_id']] = {s['slot']: str(s['id']) for s in r['slots']
                                      if s.get('id') and str(s['id']) != str(r.get('chosen_id'))}
    return out


def audit():
    bans = ban_records()
    result = {}
    for f in sorted(glob.glob(str(ROOT / 'data-runtime/wa-matchlog/*.jsonl'))):
        rows = []
        for l in open(f, encoding='utf8'):
            try:
                rows.append(json.loads(l))
            except ValueError:
                pass
        if not rows:
            continue
        match = Path(f).stem
        acc = next((r.get('account') for r in rows if r.get('account')), None)
        res = next((r.get('result') for r in reversed(rows) if r.get('result')), None)
        at = next((r.get('at') for r in rows if r.get('at')), None)
        used, total, unnamed = set(), 0, 0
        casters = Counter()
        for r in rows:
            for e in r.get('enemies') or ():
                total += 1
                if e.get('cid'):
                    used.add(str(e['cid']))
                else:
                    unnamed += 1
            for ev in r.get('events') or ():
                if ev.get('kind') == 'enemy_skill_seen' and ev.get('cid'):
                    casters[str(ev['cid'])] += 1
        ban_ids = bans.get(match)
        # 2026-11-30 18:10 visual check of 6 flagged matches: the ban record often held only 3 of the 4 fighters (one
        # slot unread), so the 4th looked 'undrafted' while the bot had named it correctly; and casters never named
        # were unnamed ('?'), not misnamed. Wrong names need a COMPLETE ban record; missing names are counted apart.
        complete = bool(ban_ids) and len(set(ban_ids.values())) >= 4
        ban_fam0 = {family(c) for c in (ban_ids or {}).values()}
        misread = sorted(c for c, k in casters.items() if k >= 2 and c not in used
                         and complete and family(c) in ban_fam0 and len(used) >= 4)   # all 4 named, caster not one of them
        never_named = sorted(c for c, k in casters.items() if k >= 2 and c not in used and c not in misread)
        used_fam = {family(c) for c in used}
        # named in battle but not among the opponent's picks on a COMPLETE ban record (the 테츠야 case)
        ban_diff = sorted(c for c in used if family(c) not in ban_fam0) if complete else []
        result[match] = {'account': acc, 'day': time.strftime('%Y-%m-%d', time.localtime(at)) if at else None,
                         'result': res, 'used': sorted(used), 'casters': dict(casters), 'ban_ids': ban_ids,
                         'misread': misread, 'ban_diff': ban_diff, 'never_named': never_named,
                         'ban_complete': complete,
                         'unnamed_share': round(unnamed / total, 3) if total else None,
                         'status': 'bad' if misread else 'suspect' if ban_diff else 'unnamed' if never_named
                         else 'ok' if casters else 'no_evidence'}
    return result


def main():
    res = audit()
    (ROOT / 'data-runtime/enemy-id-audit.json').write_text(json.dumps(
        {'built': time.strftime('%Y-%m-%d %H:%M'), 'matches': res}, ensure_ascii=False, indent=1), encoding='utf8')
    by = defaultdict(Counter)
    for m in res.values():
        by[m['account']][m['status']] += 1
        by[m['account']]['total'] += 1
    for acc in sorted(k for k in by if k):
        c = by[acc]
        print('%s total %d: ok %d · wrong name(confirmed) %d · wrong name(suspect) %d · enemy never named %d · no evidence %d' % (
            acc, c['total'], c['ok'], c['bad'], c['suspect'], c['unnamed'], c['no_evidence']))
    days = defaultdict(Counter)
    for m in res.values():
        days[m['day']][m['status']] += 1
    print('by day:', {d: dict(c) for d, c in sorted(days.items()) if d})
    pairs = Counter()
    for m in res.values():
        for x in m['misread']:
            wrong = [u for u in m['used'] if u not in set(m['casters'])] or ['?']
            pairs['%s -> named %s' % (name(x), '/'.join(name(w) for w in wrong))] += 1
    print('most frequent confirmed misreads:')
    for p, k in pairs.most_common(20):
        print('  %d  %s' % (k, p))
    un = [m['unnamed_share'] for m in res.values() if m['unnamed_share'] is not None]
    print('enemy rows without a monster id: mean %.1f%%' % (100 * sum(un) / len(un)))


if __name__ == '__main__':
    main()
