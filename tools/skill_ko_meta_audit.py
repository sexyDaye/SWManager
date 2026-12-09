"""World Arena focus audit of the Korean skill knowledge (design 24 ③⑤, 2026-11-25).

User: "월드아레나에 중점적으로 쓰이는 몬스터는 더욱더 빠삭하게 설계해야해" — every monster that is
picked in Punisher 2+3 (lucksack S39 group 103, pick rate >= 1%) or is in 옥절's favorites must have
all skills with Korean name + text, max-level cooldown agreeing with the English KB, and its
mechanics (form, revive, low-HP burst, cooldown effects) flagged.
Writes docs/design/skill-kb-wa-audit.md and prints the problems.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from build_meta_stats import parse_packed  # noqa: E402

MIN_PICK = 0.01


def bad(name):
    return not name or len(name) > 22 or bool(re.search(r'[.%]|^L[vV]|쿨타임', name))


def audit():
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    lk = ROOT / 'data-reference/lucksack-s39-p23'
    meta = parse_packed((lk / 'packed.txt').read_text(encoding='utf8'))['summary']
    names = json.loads((lk / 'names.json').read_text(encoding='utf8'))['names']
    fav = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']
    focus = {cid: s['pick_rate'] for cid, s in meta.items() if s['pick_rate'] >= MIN_PICK}
    for cid in fav:
        focus.setdefault(str(cid), meta.get(str(cid), {}).get('pick_rate', 0.0))
    rows, problems = [], []
    for cid, pick in sorted(focus.items(), key=lambda x: -x[1]):
        m = kb.get(cid) or {}
        skills = m.get('skills', [])
        issues = []
        if not m:
            issues.append('KB에 없음')
        if not any(x.get('name_ko') for x in skills):
            issues.append('한글 수집 없음')
        elif not m.get('name_ko'):
            issues.append('몬스터 한글명 판독 실패(스킬은 있음)')
        for s in skills if any(x.get('name_ko') for x in skills) else []:
            if bad(s.get('name_ko', '')):
                issues.append('%d번 이름 없음/오판독' % s['slot'])
            elif not s.get('text_ko'):
                issues.append('%d번 설명 없음' % s['slot'])
            if s.get('cooldown_ko'):
                issues.append('%d번 만렙 쿨 KB %s ≠ 한글 %s' % (s['slot'], s['cooldown'], s['cooldown_ko']))
        mech = sorted(m.get('mechanics', {}))
        cdfx = sorted({e for s in skills for e in s.get('cooldown_effects', [])})
        rows.append((cid, names.get(cid, m.get('name', cid)), m.get('name_ko') or '-', pick, cid in fav,
                     ' / '.join('%d %s(%s)' % (s['slot'], s.get('name_ko', '?'), s.get('cooldown') or '-') for s in skills),
                     ', '.join(mech + cdfx), '; '.join(issues) or 'OK'))
        if issues:
            problems.append((cid, names.get(cid, cid), issues))
    return rows, problems


def write(rows, problems):
    out = ['# 월드아레나 중점 몬스터 스킬 지식 검수', '',
           '자동 생성: tools/skill_ko_meta_audit.py (lucksack S39 심판자 2+3 픽률 >= 1% + 옥절 즐겨찾기). '
           '스킬 표기: 슬롯 한글명(만렙 쿨). 특성: mechanics + 쿨 관련 효과.', '',
           '- 대상 %d마리, 문제 %d마리' % (len(rows), len(problems)), '',
           '| id | 이름 | 한글명 | 픽률 | 옥절 | 스킬 | 특성 | 검수 |', '|---|---|---|---|---|---|---|---|']
    for cid, name, ko, pick, fav, sk, mech, st in rows:
        out.append('| %s | %s | %s | %.1f%% | %s | %s | %s | %s |' % (cid, name, ko, pick * 100, 'O' if fav else '',
                                                                   sk, mech, st))
    path = ROOT / 'docs/design/skill-kb-wa-audit.md'
    path.write_text('\n'.join(out) + '\n', encoding='utf-8')
    return path


if __name__ == '__main__':
    rows, problems = audit()
    print(write(rows, problems), len(rows), 'focus,', len(problems), 'with problems')
    for p in problems:
        print('  ', p)
