"""Collect in-game '몬스터 정보 → 사용 정보 / 통계' for World Arena focus monsters (design 25 §11.1 ①, D2).

2026-11-25 user: "게임안 사용정보탭은 지금처럼 읽고 저장하는걸 자동화하는 py를 만들어서 작업하는거야? … 미리 만들어둬요".
Account2 (옥절, adb 127.0.0.1:16416). Start with the collection detail popup open on the first monster
of an element list (or let `all` open it). The list is walked with '>' exactly like collect_skills.py;
only monsters in the target set (World Arena pick rate >= 1% in Punisher 2+3 + 옥절 favorites,
identified by element + base stats; second awakenings by tapping the awakening portrait to the
orange-star form) get the info window:
  popup '몬스터 정보' (530,220) -> tabs 토론 (390,75) / 커뮤니티 (528,75) / 사용 정보 (664,75) / 통계 (800,75)
  -> for '사용 정보' and '통계': screenshot (+ up to SCROLLS swipes for longer pages) and OCR text
  -> info window X (900,30) -> back on the popup -> '>'.
World Arena itself is NOT in '사용 정보' (only deck contents: arena defense, guild war, siege — 바네사 with
24.6% World Arena picks shows '아레나 · 월드 길드전'), so World Arena use comes from the lucksack pick rate (the
target set); '사용 정보' is kept as one screenshot for reference only.
Raw evidence is kept for re-parsing: data-runtime/usage/<cid>-<tab>-<n>.png and
data-runtime/usage/usage.jsonl ({cid, name_ko, element, tab, page, lines:[{text, x, y}]}).
Parsing into rune sets / main stats (usage-builds.json) is a separate step (parse_usage) finalised
after the first screen is inspected — layout unknown until then.
Only taps: '>' / awakening portrait / '몬스터 정보' / its tabs / its X / swipes inside its list.
Never touches write box '작성', likes, buy/upgrade buttons.

Usage: collect_usage.py [--serial 127.0.0.1:16448] first          # inspect: open info on the current popup monster, save tabs, stop
       collect_usage.py all [Fire ...]   # walk element lists, collect targets
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_skills as cs  # noqa: E402
from collect_skills import ROOT, cap, crop, ocr_lines, tap  # noqa: E402

OUT = ROOT / 'data-runtime/usage'
INFO_BUTTON = (275, 114)        # '몬스터 정보' on the detail popup (1000-scale, button centre)
TABS = {'사용 정보': (664, 75), '통계': (800, 75)}
INFO_CLOSE = (900, 30)
SCROLLS = 2
MIN_PICK = 0.01


def targets():
    """(element, base stats) -> com2us id for the World Arena focus set (1A and 2A forms)."""
    sys.path.insert(0, str(ROOT / 'tools'))
    from build_meta_stats import parse_packed
    lk = ROOT / 'data-reference/lucksack-s39-p23'
    meta = parse_packed((lk / 'packed.txt').read_text(encoding='utf8'))['summary']
    focus = {cid for cid, s in meta.items() if s['pick_rate'] >= MIN_PICK}
    prof = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
    focus |= {str(c) for c in prof.get('favorites', [])}
    data = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))['monsters']
    rows = list(data.values()) if isinstance(data, dict) else data
    # 2026-11-25 (peer session report): collab twins share base stats (예니퍼 29412 / 타르니샤 29812,
    # 바예크 / 아슈르, 카산드라 / 페데리카 …) — one key held only one id, so both pages were saved as one.
    # Every monster with those stats is kept; walk() picks the one whose Korean name is on screen.
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    key = lambda m: (m['element'], (m['base_stats']['base_hp'], m['base_stats']['base_attack'],
                                    m['base_stats']['base_defense'], m['base_stats']['speed']))
    keys = {key(m) for m in rows if str(m['com2us_id']) in focus}
    out = {}
    for m in rows:
        if m.get('base_stats') and key(m) in keys and len(str(m['com2us_id'])) == 5:
            out.setdefault(key(m), []).append({'cid': str(m['com2us_id']), 'awaken': m.get('awaken_level'),
                                               'focus': str(m['com2us_id']) in focus, 'name': m.get('name') or '',
                                               'name_ko': (kb.get(str(m['com2us_id'])) or {}).get('name_ko') or ''})
    return out


def pick(cands, name):
    """The candidate shown on screen. Collab twins (different English names: Yennefer / Tarnisha)
    are told apart by how the Korean screen name sounds (rta_local.ko_names); the two forms of one
    monster or KB copies (same English name) -> the World Arena (focus) id. None when unclear."""
    if not cands:
        return None
    english = {c['name'] for c in cands}
    if len(english) > 1:
        from rta_local.ko_names import best_by_sound
        reps = {}
        for c in cands:
            reps.setdefault(c['name'], c)
        key = best_by_sound(name, [(en, en) for en in reps]) if name else None
        if key is None:
            return None
        group = [c for c in cands if c['name'] == key]
    else:
        group = cands
    return next((c for c in group if c['focus']), group[0])


CHART = (112, 195, 845, 500)                 # bar chart area of the 통계 tab
DROPDOWN = (765, 133)
OPTIONS = {'sets': 187, 'slot2': 237, 'slot4': 284, 'slot6': 332}   # '룬 세트 종류', '룬 옵션(2/4/6번)'


def parse_chart(im):
    """Bars of the 통계 chart -> [(label, percent)]. Percent words sit above each bar, the label
    (one or two lines, e.g. '폭주' / '응보') below it; paired by x."""
    part = crop(im, CHART)
    part = part.resize((part.width * 2, part.height * 2))
    words = [w for l in ocr_lines(part) for w in l.get('words', [])]
    pct = [(w['x'] + w['width'] / 2, float(w['text'].rstrip('%'))) for w in words
           if re.fullmatch(r'\d{1,3}(\.\d)?%', w['text'])]
    labels = [w for w in words if not re.search(r'\d', w['text'])]
    out = []
    for x, v in sorted(pct):
        col = sorted((w for w in labels if abs(w['x'] + w['width'] / 2 - x) < 70), key=lambda w: w['y'])
        out.append(('+'.join(w['text'] for w in col) or '?', v))
    return out


def info_open(im):
    head = ' '.join(l['text'] for l in ocr_lines(crop(im, (380, 10, 640, 55))))
    return '몬스터 정보' in head or '몬스터정보' in head


def collect_info(cid, name, element, fh):
    """Open '몬스터 정보' -> 통계 tab -> rune sets and slot 2/4/6 main stats (top players' builds);
    also the first page of '사용 정보' (contents it is used in). Saves png + parsed bars; closes."""
    tap(*INFO_BUTTON)
    time.sleep(2.2)
    if not info_open(cap()):
        print('info window did not open for', cid, name)
        return False
    OUT.mkdir(parents=True, exist_ok=True)
    row = {'cid': cid, 'name_ko': name, 'element': element, 'at': time.strftime('%Y-%m-%d %H:%M:%S')}
    tap(*TABS['사용 정보'])
    time.sleep(2.0)
    im = cap()
    im.save(OUT / ('%s-use.png' % cid))
    row['use_lines'] = [l['text'] for l in ocr_lines(crop(im, (115, 110, 845, 480)))]
    tap(*TABS['통계'])
    time.sleep(2.0)
    for key, y in OPTIONS.items():
        tap(*DROPDOWN)
        time.sleep(1.2)
        tap(760, y)
        time.sleep(1.8)
        im = cap()
        im.save(OUT / ('%s-%s.png' % (cid, key)))
        row[key] = parse_chart(im)
    fh.write(json.dumps(row, ensure_ascii=False) + chr(10))
    fh.flush()
    tap(*DROPDOWN)                         # leave the dropdown on '룬 세트 종류'
    time.sleep(1.0)
    tap(760, OPTIONS['sets'])
    time.sleep(1.0)
    tap(*INFO_CLOSE)
    time.sleep(1.8)
    return True


def first():
    """Inspection run on the monster the popup shows now."""
    im = cap()
    name = cs.clean_name(ocr_lines(crop(im, (300, 38, 700, 88)).resize((800, 100))))
    el = cs.element(im)
    with open(OUT.parent / 'usage-first.jsonl', 'a', encoding='utf-8') as fh:
        collect_info('first', name, el, fh)
    print('saved', OUT, name, el)


def walk(element, tset, fh, n=400, max_hits=None):
    prev = None
    hits = 0
    for _ in range(n):
        im = cap()
        if cs.has_toggle(im) and not cs.awakened(im) and not cs.second_awakened(im):
            tap(766, 130)
            time.sleep(2.2)
            im = cap()
        head = ocr_lines(crop(im, (300, 38, 700, 88)).resize((800, 100)))
        raw = ' '.join(l['text'] for l in head)
        if '호문' in raw or '진화' in raw or '스킬 정보' in raw:
            print('homunculus / skill evolution - stop', raw)
            break
        name = cs.clean_name(head)
        el = cs.element(im)
        st = tuple(cs.stats(im, el))
        if (name, st) == prev:
            print('same monster again - end of list', name)
            break
        prev = (name, st)
        cands = tset.get((el, st)) or []
        c = pick(cands, name)
        if cands and c is None:
            print('ambiguous twins, skipped', el, name, [x['cid'] for x in cands], flush=True)
        hit = (c['cid'], c['awaken']) if c and c['focus'] else None
        if hit and hit[0] in DONE:
            hit = None                                  # already collected (restart / second pass)
        if hit and hit[1] == 1:
            collect_info(hit[0], name, el, fh)
            DONE.add(hit[0])
            print('usage', el, name, hit[0], flush=True)
            hits += 1
            if max_hits and hits >= max_hits:
                return
        if (el, st) in A2_PARENTS:
            tap(766, 130)                               # second awakening of a focus monster
            time.sleep(2.5)
            im2 = cap()
            if cs.second_awakened(im2):
                st2 = tuple(cs.stats(im2))
                c2 = pick(tset.get((el, st2)) or [], name)
                hit2 = (c2['cid'], c2['awaken']) if c2 and c2['focus'] else None
                if hit2:
                    collect_info(hit2[0], name, el, fh)
                    print('usage 2A', el, name, hit2[0], flush=True)
            for _ in range(3):
                tap(766, 130)
                time.sleep(2.2)
                if cs.awakened(cap()):
                    break
        tap(*cs.NEXT)
        time.sleep(1.8)


A2_PARENTS = set()
DONE = set()


def all_elements(els):
    tset = targets()
    a2 = {c['cid'] for v in tset.values() for c in v if c['awaken'] == 2 and c['focus']}
    data = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))['monsters']
    rows = {str(m['com2us_id']): m for m in (data.values() if isinstance(data, dict) else data)}
    for cid in a2:                                       # awakened parent (id - 20) stats -> toggle there
        p = rows.get(str(int(cid) - 20))
        if p:
            b = p['base_stats']
            A2_PARENTS.add((p['element'], (b['base_hp'], b['base_attack'], b['base_defense'], b['speed'])))
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / 'usage.jsonl').exists():
        # Only rows whose screen name fits the id count as done (twin rows saved under the wrong
        # id before the 2026-11-25 fix are collected again under the right one).
        kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
        for l in (OUT / 'usage.jsonl').read_text(encoding='utf8').splitlines():
            if not l.strip():
                continue
            r = json.loads(l)
            ko = ((kb.get(r['cid']) or {}).get('name_ko') or '').replace(' ', '')
            shown = (r.get('name_ko') or '').replace(' ', '')
            if not ko or not shown or ko in shown or shown in ko:
                DONE.add(r['cid'])
    with open(OUT / 'usage.jsonl', 'a', encoding='utf-8') as fh:
        for el in els:
            cs.open_first(el)
            print('== %s usage pass' % el, flush=True)
            walk(el, tset, fh)


if __name__ == '__main__':
    # 2026-11-25 user: run on 희옥 (account3, 127.0.0.1:16448) in parallel with 옥절's skill collection.
    if '--serial' in sys.argv:
        i = sys.argv.index('--serial')
        cs.SER = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        OUT = OUT                                     # same output folder; only the device differs
    if sys.argv[1] == 'first':
        first()
    elif sys.argv[1] == 'all':
        all_elements(sys.argv[2:] or ['Fire', 'Water', 'Wind', 'Light', 'Dark'])
