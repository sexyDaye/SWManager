"""Parse the in-game usage captures into data-reference/usage-builds.json (design 25 §11.3, D2).

Input: data-runtime/usage/usage.jsonl + the saved screens <cid>-use.png / -slot2.png / -slot4.png /
-slot6.png / -sets.png from tools/okjeol_ui/collect_usage.py (re-parse any time; capture is kept).

Per monster:
  wa_main   used in World Arena: lucksack S39 Punisher 2+3 pick rate >= 1% (user 2026-11-25: not used
            in World Arena -> excluded). '사용 정보' cannot tell: it lists deck contents only (arena
            defense, guild war, siege), World Arena never appears there.
  slot2/4/6 [(stat, percent)] canonical stats: atk hp def spd cd cr acc res other
  sets      [(label, percent)]
  build     user rule table (doc 25 §11.3): dealer / hp_dealer / def_dealer / bruiser / debuffer / support
  dealer_usage  P(slot4 crit-type) x P(slot6 = damage stat) with the skill's scale (atk/hp/def)
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from swmanager.daily_missions import ocr_lines  # noqa: E402

SRC = ROOT / 'data-runtime/usage'
K = 1.92
CANON = (('치명피해', 'cd'), ('치명타피해', 'cd'), ('치피', 'cd'), ('치명확률', 'cr'), ('치명타확률', 'cr'), ('치확', 'cr'),
         ('공격속도', 'spd'), ('속도', 'spd'), ('공격력', 'atk'), ('체력', 'hp'), ('방어력', 'def'),
         ('효과적중', 'acc'), ('적중', 'acc'), ('효과저항', 'res'), ('저항', 'res'), ('정확', 'acc'), ('기타', 'other'))
CHART = (112, 195, 845, 500)


def canon(label):
    t = re.sub(r'[\s+%]', '', label or '')
    for k, v in CANON:
        if k in t:
            return v
    return None


def crop(im, box):
    return im.crop(tuple(int(v * K) for v in box))


def pad_ocr(img, scale, bg=(60, 45, 35)):
    p = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))
    pad = Image.new('RGB', (p.width + 80, p.height + 80), bg)
    pad.paste(p, (40, 40))
    return ocr_lines(pad)


def bars(im):
    """(x, percent) of every bar label above the bars. 2026-11-25 (peer report: 68 of 632 charts summed
    < 85%, the biggest bar often missing): OCR glued a grid-line '-' to '74.0%', read '71.4%' as
    '71:4%' / '71.496' / '71.40/0'. Several scales are read, every number-like read is normalised and
    kept as a candidate per bar (x), and the candidates whose total is closest to 100% win."""
    import itertools
    part = crop(im, CHART)
    cands = {}
    for scale in (2, 3, 1.5, 2.5):
        for l in pad_ocr(part, scale):
            for w in l.get('words', []):
                t = w['text'].replace(':', '.').replace(',', '.').replace('0/0', '%').replace('o/o', '%')
                t = re.sub(r'(\d+\.\d)96$', r'\1%', t)
                m = re.search(r'(\d{1,3}(?:\.\d)?)\s*%', t)
                if not m or float(m.group(1)) > 100:
                    continue
                x = (w['x'] - 40 + w['width'] / 2) / scale / K + CHART[0]
                key = next((k for k in cands if abs(x - k) < 30), x)
                cands.setdefault(key, set()).add(float(m.group(1)))
    keys = sorted(cands)
    if not keys:
        return []
    best = None
    for combo in itertools.product(*[sorted(cands[k]) for k in keys]):
        err = abs(sum(combo) - 100)
        if best is None or err < best[0]:
            best = (err, combo)
        if len(keys) > 7 and best[0] < 1:
            break
    return list(zip(keys, best[1]))


def column_label(im, x):
    """Label under one bar: try several scales/binarisations, keep the first canonical/known read."""
    box = (x - 50, 452, x + 50, 497)
    c = crop(im, box)
    reads = []
    for scale in (3, 4, 2):
        reads.append(' '.join(l['text'] for l in pad_ocr(c, scale)))
    a = np.asarray(c).astype(int)
    b = Image.fromarray(np.where(a.min(2) > 150, 0, 255).astype('uint8')).convert('RGB')
    for scale in (2, 3):
        reads.append(' '.join(l['text'] for l in pad_ocr(b, scale, bg=(255, 255, 255))))
    for r in reads:
        if canon(r):
            return r
    return max(reads, key=len) if reads else ''


def chart(path):
    if not path.exists():
        return []
    im = Image.open(path).convert('RGB')
    return [(column_label(im, x), v) for x, v in bars(im)]


def wa_main(path):
    if not path.exists():
        return None
    im = Image.open(path).convert('RGB')
    text = ' '.join(l['text'] for l in pad_ocr(crop(im, (115, 110, 845, 480)), 1.5)).replace(' ', '')
    if '사용정보가존재하지' in text:
        return False
    return '월드아레나' in text


def classify(s2, s4, s6, scale):
    def top(rows):
        rows = [(canon(l), v) for l, v in rows if canon(l) and canon(l) != 'other']
        return max(rows, key=lambda r: r[1])[0] if rows else None
    def p(rows, keys):
        return sum(v for l, v in rows if canon(l) in keys) / 100.0
    dmg = {'hp'} if 'hp' in scale and 'atk' not in scale else {'def'} if 'def' in scale and 'atk' not in scale else {'atk'}
    t4, t6 = top(s4), top(s6)
    crit4 = p(s4, {'cd', 'cr'})
    usage = round(max(crit4, p(s4, {'atk'}) * p(s6, {'atk'})) * p(s6, dmg | ({'atk'} if crit4 else set())), 3)
    if t6 in ('acc',):
        build = 'debuffer'
    elif t4 in ('cd', 'cr') and t6 in dmg:
        build = 'hp_dealer' if dmg == {'hp'} else 'def_dealer' if dmg == {'def'} else 'dealer'
    elif t4 == 'atk' and t6 == 'atk':
        build = 'dealer'
    elif t4 in ('cd', 'cr'):
        build = 'bruiser'
    elif t4 is None or t6 is None:
        build = 'unknown'
    else:
        build = 'support'
    return build, usage


def wa_picks():
    sys.path.insert(0, str(ROOT / 'tools'))
    from build_meta_stats import parse_packed
    lk = ROOT / 'data-reference/lucksack-s39-p23'
    return {cid: v['pick_rate'] for cid, v in parse_packed((lk / 'packed.txt').read_text(encoding='utf8'))['summary'].items()}


def parse():
    picks = wa_picks()
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    prof = json.loads((ROOT / 'data-reference/dealer-profile.json').read_text(encoding='utf8'))['monsters']
    out = {}
    cat = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))['monsters']
    cat = {str(m['com2us_id']): m for m in (cat.values() if isinstance(cat, dict) else cat)}
    from rta_local.ko_names import best_by_sound
    rows = []
    for line in (SRC / 'usage.jsonl').read_text(encoding='utf8').splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        cid = r['cid']
        m = cat.get(cid)
        if m and r.get('name_ko'):
            # Rows saved before the 2026-11-25 twin fix (예니퍼's page under Tarnisha's id …): the
            # screen name decides; a row whose page belongs to the other twin is dropped (its
            # screenshots carry the wrong id; the right monster was collected again after the fix).
            st = (m['element'], tuple(m['base_stats'].values()))
            twins = [(k, v['name']) for k, v in cat.items() if len(k) == 5 and v.get('base_stats')
                     and (v['element'], tuple(v['base_stats'].values())) == st]
            if len({n for _, n in twins}) > 1 and best_by_sound(r['name_ko'], twins) != cid:
                continue
        rows.append(r)
    latest = {}
    for r in rows:
        latest[r['cid']] = r                     # the newest capture of each id wins

    def one(r):
        cid = r['cid']
        s2, s4, s6 = (chart(SRC / ('%s-slot%d.png' % (cid, n))) for n in (2, 4, 6))
        sets = chart(SRC / ('%s-sets.png' % cid))
        scale = ((prof.get(cid) or {}).get('main_skill') or {}).get('scale') or ['atk']
        build, usage = classify(s2, s4, s6, scale)
        return cid, {'name': (kb.get(cid) or {}).get('name'), 'name_ko': r.get('name_ko'),
                     'wa_main': picks.get(cid, 0) >= .01, 'wa_pick_rate': picks.get(cid, 0), 'slot2': s2, 'slot4': s4,
                     'slot6': s6, 'sets': sets, 'build': build, 'dealer_usage': usage, 'at': r.get('at')}

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as pool:                 # each OCR is its own PowerShell process
        for cid, row in pool.map(one, latest.values()):
            out[cid] = row
    return out


if __name__ == '__main__':
    data = parse()
    dst = ROOT / 'data-reference/usage-builds.json'
    dst.write_text(json.dumps({'schema': 1, 'monsters': data}, ensure_ascii=False, indent=1), encoding='utf-8')
    for cid, v in data.items():
        print(cid, v['name_ko'], v['wa_main'], v['build'], v['dealer_usage'], v['slot2'][:2], v['slot4'][:2], v['slot6'][:2])
