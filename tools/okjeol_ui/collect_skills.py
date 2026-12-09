"""Collect Korean skill names/descriptions from the in-game monster collection (design 24, ③).

2026-11-25 user: "몬스터 컬렉션에서 하나하나 찾아보면서 스킬과 정보 정리 … 전속성 전체스킬들 모두",
"작업은 옥절계정으로 진행해요". Runs on account2 (adb 127.0.0.1:16416) with the collection detail
popup already open on the awakened form (the awakened toggle persists across the '>' arrow).

Per monster: OCR the Korean name and the base stats (HP/ATK/DEF/SPD match swarfarm base_stats
exactly, so the KB com2us id is found by element + stats), long-press every skill icon (right
column, top = last slot, bottom = skill 1) and OCR the tooltip (name + description). Read-only:
only long-presses on skill icons and the '>' arrow are sent — no buy/upgrade buttons are touched.

Usage: collect_skills.py N [out.jsonl]   (appends; stops when the same monster repeats)
"""
import io
import json
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from swmanager.daily_missions import ocr_lines  # noqa: E402
sys.path.insert(0, str(ROOT / 'tools'))
from merge_skill_ko import catalog  # noqa: E402
CATALOG = catalog()

ADB = r'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'
SER = '127.0.0.1:16416'
K = 1.92                                   # 1000-wide layout -> raw 1920 pixels
OUT_DIR = ROOT / 'data-runtime/skill-collect'
NEXT = (850, 265)
FORM_BUTTON = (688, 448)
ICON_X = 766
TOOLTIP = (355, 80, 730, 505)
ELEMENT_TABS = {'Fire': 376, 'Water': 436, 'Wind': 498, 'Light': 560, 'Dark': 622}


def adb(*a, timeout=20):
    return subprocess.run([ADB, '-s', SER, *a], capture_output=True, timeout=timeout)


def cap():
    return Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p').stdout)).convert('RGB')


def tap(x, y):
    adb('shell', 'input', 'tap', str(int(x * K)), str(int(y * K)))


def hold(x, y, ms=1700):
    p = (str(int(x * K)), str(int(y * K)))
    threading.Thread(target=adb, args=('shell', 'input', 'swipe', *p, *p, str(ms)), daemon=True).start()


def crop(im, box):
    return im.crop(tuple(int(v * K) for v in box))


def icons(im):
    """Centers (1000 scale) of skill icons, top to bottom, from the icons' light left frame line
    (x≈736). Brightness of the icon itself misses dark passive icons (소노라·타가로스·칼린)."""
    v = np.asarray(im.convert('HSV'))[..., 2].astype(int)
    col = v[:, 1411:1416].max(1)
    lit = [y for y in range(330, 975) if col[y] > 110]
    runs, cur = [], []
    for y in lit:
        if cur and y - cur[-1] > 3:
            runs.append(cur)
            cur = []
        cur.append(y)
    if cur:
        runs.append(cur)
    return [round((r[0] + r[-1]) / 2 / K) for r in runs if r[-1] - r[0] >= 90]


def element(im):
    """Selected element tab = the brightest ring along the bottom row."""
    hsv = np.asarray(im.convert('HSV')).astype(int)
    score = {e: hsv[int(512 * K):int(548 * K), int((x - 22) * K):int((x + 22) * K), 2].mean()
             for e, x in ELEMENT_TABS.items()}
    return max(score, key=score.get)


def awakened(im):
    """Awakened forms show pink stars in the title; unawakened gold, material white."""
    a = np.asarray(crop(im, (300, 40, 700, 85))).astype(int)
    pink = (a[..., 0] > 190) & (a[..., 2] > 150) & (a[..., 1] < 120)
    return bool(pink.sum() > 60)


def second_awakened(im):
    """Second awakening shows orange-red stars (다리온 2차 각성 ★×6). Only the part right of the
    name is checked: the fire element icon left of it is the same orange."""
    head = ocr_lines(crop(im, (300, 38, 700, 88)).resize((800, 100)))
    ends = [w['x'] + w['width'] for l in head for w in l.get('words', [])]
    x0 = 300 + (max(ends) / 2 if ends else 120) + 4
    a = np.asarray(crop(im, (x0, 40, 720, 85))).astype(int)
    orange = (a[..., 0] > 200) & (a[..., 1] > 50) & (a[..., 1] < 150) & (a[..., 2] < 90)
    return bool(orange.sum() > 60)


def a2_targets():
    """(element, awakened base stats) of every monster that has a second awakening (cid = 1A + 20)."""
    data = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))['monsters']
    rows = list(data.values()) if isinstance(data, dict) else data
    by = {m['com2us_id']: m for m in rows}
    out = {}
    for m in rows:
        if m.get('awaken_level') == 2 and by.get(m['com2us_id'] - 20):
            b = by[m['com2us_id'] - 20]
            st = b['base_stats']
            out[(b['element'], (st['base_hp'], st['base_attack'], st['base_defense'], st['speed']))] = m['name']
    return out


def run_a2(n, out):
    """Second-awakening pass (2026-11-25): walk the list on the awakened forms; where a 2A exists,
    tap the awakening portrait once more (pink -> orange stars), read its skills as awaken 2, then
    tap until the pink awakened form is back before '>'."""
    pool = ThreadPoolExecutor(2)
    targets = a2_targets()
    prev = None
    with open(out, 'a', encoding='utf-8') as fh:
        for _ in range(n):
            im = cap()
            if has_toggle(im) and not awakened(im) and not second_awakened(im):
                tap(766, 130)
                time.sleep(2.2)
                im = cap()
            head = ocr_lines(crop(im, (300, 38, 700, 88)).resize((800, 100)))
            raw = ' '.join(l['text'] for l in head)
            if '호문' in raw or '진화' in raw or '스킬 정보' in raw or '스킬정보' in raw:
                print('homunculus / skill evolution - stop', raw)
                break
            name = clean_name(head)
            el = element(im)
            st = stats(im, el)
            key = (name, tuple(st))
            if key == prev:
                print('same monster again - end of list', name)
                break
            prev = key
            if (el, tuple(st)) in targets or (len(st) == 4 and any(
                    e == el and sum(a == b for a, b in zip(k, st)) >= 3 for e, k in targets)):
                tap(766, 130)
                time.sleep(2.5)
                im2 = cap()
                if second_awakened(im2):
                    st2 = stats(im2)
                    row = read_skills(pool, im2, name, el, st2, icons(im2), 0)
                    row['awaken'] = 2
                    row['stats'] = st2
                    fh.write(json.dumps(row, ensure_ascii=False) + chr(10))
                    fh.flush()
                    print('2A', el, name, st2, [x['name'] for x in row['skills']], flush=True)
                for _ in range(3):                    # back to the pink awakened form
                    tap(766, 130)
                    time.sleep(2.2)
                    if awakened(cap()):
                        break
            tap(*NEXT)
            time.sleep(1.8)


def has_toggle(im):
    """Awakening toggle portrait at the top of the icon column."""
    v = np.asarray(crop(im, (740, 100, 795, 104)).convert('HSV'))[..., 2]   # its light top frame
    return bool(v.mean() > 100)


def text(lines):
    return ' '.join(l['text'] for l in lines).strip()


def stat_line(im, y):
    part = crop(im, (288, y - 14, 362, y + 14))
    part = part.resize((part.width * 2, part.height * 2))
    pad = Image.new('RGB', (part.width + 60, part.height + 60), (60, 45, 35))
    pad.paste(part, (30, 30))
    got = re.findall(r'\d+', ' '.join(l['text'] for l in ocr_lines(pad)).replace(',', ''))
    return int(''.join(got)) if got else 0


def stats_binary(im):
    """White stat digits only (min RGB > 165) as black on white — models behind the numbers vanish."""
    part = np.asarray(crop(im, (290, 360, 365, 482))).astype(int)
    b = Image.fromarray(np.where(part.min(2) > 165, 0, 255).astype('uint8'))
    b = b.resize((b.width * 2, b.height * 2))
    pad = Image.new('L', (b.width + 80, b.height + 80), 255)
    pad.paste(b, (40, 40))
    return [int(n) for l in ocr_lines(pad.convert('RGB')) for n in re.findall(r'\d+', l['text'].replace(',', ''))]


def known(element, nums):
    return len(nums) == 4 and any(e == element and s == tuple(nums) for e, s, _ in CATALOG)


def stats(im, element=None):
    """Base HP/ATK/DEF/SPD: binarized block, then raw block, then per-line OCR."""
    first = stats_binary(im)
    if known(element, first[-4:]):
        return first[-4:]
    nums = []
    part = crop(im, (290, 360, 360, 482))
    for scale in (2.0, 1.5):
        lines = ocr_lines(part.resize((int(part.width * scale), int(part.height * scale))))
        nums = [int(n) for l in lines for n in re.findall(r'\d+', l['text'].replace(',', ''))]
        if len(nums) >= 4:
            nums = nums[-4:]
            break
    if element and len(nums) == 4 and any(e == element and s == tuple(nums) for e, s, _ in CATALOG):
        return nums
    lines = [stat_line(im, y) for y in (375, 405, 436, 466)]
    if known(element, lines):
        return lines
    for cand in (first[-4:], nums, lines):
        if len(cand) == 4 and all(cand):
            return cand
    return nums or first


def tip_box(im):
    """The open tooltip, found by its light frame: the right border (x≈716) gives top/bottom, the
    top border row gives the left edge. The dark-panel ratio failed over bright models (헬레나 날개)."""
    v = np.asarray(im.convert('HSV'))[..., 2].astype(int)
    col = v[:, 1372:1380].max(1)
    lit = [y for y in range(int(40 * K), int(520 * K)) if col[y] > 110]
    if not lit:
        return None
    runs, cur = [], [lit[0]]
    for y in lit[1:]:
        if y - cur[-1] > 6:
            runs.append(cur)
            cur = []
        cur.append(y)
    runs.append(cur)
    run = max(runs, key=lambda r: r[-1] - r[0])
    y1, y2 = run[0], run[-1]
    if y2 - y1 < 100:
        return None
    bright = (v[y1 + 8:y2 - 8, :1360] > 100).mean(0)     # the left border: a lit vertical line
    xs = [x for x in range(1350, int(120 * K), -1) if bright[x] > .7]
    if not xs:
        return None
    return (xs[0] + 4, y1 + 4, 1372, y2 - 4)


def title(img, first):
    """Big title font reads best at half scale on a padded dark canvas (전투 돌진, 밀쳐내기 …)."""
    y = min(w['y'] for w in first['words'])
    h = max(w['height'] for w in first['words'])
    t = img.crop((0, max(0, y - 12), img.width, min(img.height, y + h + 12)))
    t = t.resize((max(1, t.width // 2), max(1, t.height // 2)))
    pad = Image.new('RGB', (t.width + 60, t.height + 60), (30, 22, 18))
    pad.paste(t, (30, 30))
    got = ocr_lines(pad)
    return got[0]['text'].strip() if got else first['text'].strip()


def tooltip(img):
    """Name, description and skill-up lines ('Lv.N …') of one tooltip crop."""
    raw = [l for l in ocr_lines(img) if l['text'].strip()]
    lines = [l['text'].strip() for l in raw]
    ups = [l for l in lines[1:] if re.match(r'^L[vV]\.?\s*\d', l)]
    desc = [l for l in lines[1:] if l not in ups]
    name = title(img, raw[0]) if raw and raw[0].get('words') else (lines[0] if lines else '')
    return {'name': name, 'text': ' '.join(desc), 'levels': ups}


def clean_name(lines):
    words = [re.sub(r'\(.*?\)?$', '', w['text']) for l in lines for w in l.get('words', [])]
    while words and (len(words[0]) <= 1 or not re.fullmatch(r'[가-힣]+', words[0])):
        words.pop(0)
    return ' '.join(words)


def bad_name(name):
    """A skill 'name' that is really a description line / skill-up line / empty."""
    return (not name.strip() or len(name) > 22 or bool(re.search(r'[.%]|^L[vV]|쿨타임|^\W', name))
            or bool(re.match(r'^\d+$', name)))


def complete(out):
    """Stats of rows already collected with every KB skill (fill mode skips them)."""
    from merge_skill_ko import match, preferred
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    done = set()
    if not Path(out).exists():
        return done
    for line in Path(out).read_text(encoding='utf8').splitlines():
        r = json.loads(line)
        ms = preferred(match(CATALOG, r['element'], r.get('stats') or []))
        own = [x for x in r['skills'] if x['name'].replace(' ', '') != '리더스킬']
        if any(bad_name(x['name']) for x in own):
            continue                              # title cut off (old dark-panel crop) -> read again
        if ms and len(own) == len(kb.get(str(ms[0]['com2us_id']), {}).get('skills', [])):
            done.add((r['element'], tuple(ms[0]['base_stats'].values())))
    return done


def forms_collected(out):
    done = set()
    if Path(out).exists():
        for line in Path(out).read_text(encoding='utf8').splitlines():
            r = json.loads(line)
            if r.get('form') in (1, 2) and not any(bad_name(x['name']) for x in r['skills']):
                done.add((r['element'], tuple(r['stats']), r['form']))
    done = {(e, st) for e, st, f in done if (e, st, 3 - f) in done}
    return done


def run(n, out, fill=False):
    """fill=True: second pass over a list, long-pressing only monsters not yet complete."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pool = ThreadPoolExecutor(2)
    prev = None
    done = complete(out) if fill else set()
    forms_done = forms_collected(out) if fill else set()
    with open(out, 'a', encoding='utf-8') as fh:
        for _ in range(n):
            t0 = time.time()
            im = cap()
            if has_toggle(im) and not awakened(im):
                tap(766, 130)                     # RTA uses awakened forms; the toggle then persists
                time.sleep(2.2)
                im = cap()
            head = ocr_lines(crop(im, (300, 38, 700, 88)).resize((800, 100)))
            raw = ' '.join(l['text'] for l in head)
            if '호문' in raw or '진화' in raw or '스킬 정보' in raw or '스킬정보' in raw:
                # Homunculus: player-built skill tree; a long-press opens '스킬 진화' (mana/crystal
                # screen). Never touched — it is the last of each element list.
                print('homunculus / skill evolution - stop', raw)
                break
            name = clean_name(head)
            el, ys = element(im), icons(im)
            st = stats(im, el)
            if '호문' in name:
                # Homunculus: player-built skill tree; a long-press opens '스킬 진화' (mana/crystal
                # screen). Never touched — it is the last of each element list.
                print('homunculus - stop', name)
                break
            key = (name, tuple(st))
            if key == prev:
                print('same monster again - end of list', name)
                break
            prev = key
            form = form_button(im)
            if fill and (el, tuple(st)) in done and not (form and (el, tuple(st)) not in forms_done):
                tap(*NEXT)
                time.sleep(1.8)
                continue
            rows = [read_skills(pool, im, name, el, st, ys, 1 if form else 0)]
            if form:
                # 2026-11-25 user: "유니콘처럼 폼 변환 있는애들은 폼 변환스킬까지 다 보는게 맞는거지"
                tap(*FORM_BUTTON)
                time.sleep(2.5)
                im2 = cap()
                second = read_skills(pool, im2, name, el, st, icons(im2), 2)
                if [x['name'] for x in second['skills']] != [x['name'] for x in rows[0]['skills']]:
                    rows.append(second)
                else:
                    rows[0]['form'] = 0               # no real form button (model overlapped the spot)
                tap(*FORM_BUTTON)             # back to the first form before '>'
                time.sleep(2.2)
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + chr(10))
                fh.flush()
                print(round(time.time() - t0, 1), el, name, row['form'], st, [x['name'] for x in row['skills']])
            tap(*NEXT)
            time.sleep(1.8)


def form_button(im):
    """Form switch button (Helena unicorn/human, Masha rider …) left of the skill-1 icon."""
    v = np.asarray(crop(im, (655, 420, 718, 476)).convert('HSV'))[..., 2].astype(int)
    edge = v[:, 6:10].mean()                  # its frame line (background is a flat V 56)
    return bool(edge > 60 and v.mean() > 75)


def read_skills(pool, im, name, el, st, ys, form):
    shots = []
    for y in ys:
        hold(ICON_X, y)
        time.sleep(1.0)
        full = cap()
        box = tip_box(full)
        shots.append(full.crop(box) if box else crop(full, TOOLTIP))
        time.sleep(0.8)
    jobs = [pool.submit(tooltip, x) for x in shots]
    row = {'name_ko': name, 'element': el, 'awakened': awakened(im), 'form': form, 'stats': st, 'icons': ys,
           'skills': [j.result() for j in jobs], 'at': time.strftime('%H:%M:%S')}
    stem = '%s-%s%s' % (el, re.sub(r'\W', '', name) or 'x', '-f%d' % form if form else '')
    for i, x in enumerate(shots):
        x.save(OUT_DIR / ('%s-%d.jpg' % (stem, i)), quality=70)
    return row


TABS = {'Fire': (870, 175), 'Water': (870, 233), 'Wind': (870, 290), 'Light': (870, 348), 'Dark': (870, 405)}


def open_first(el):
    """Popup X -> collection; element tab; first cell. Verified by OCR so a stray tap never lands
    on another screen."""
    head = ' '.join(l['text'] for l in ocr_lines(crop(cap(), (380, 10, 640, 60))))
    if '컬렉션' not in head:
        tap(775, 62)                              # the detail popup's X
        time.sleep(2.0)
        head = ' '.join(l['text'] for l in ocr_lines(crop(cap(), (380, 10, 640, 60))))
    if '컬렉션' not in head:
        raise SystemExit('collection screen not found: %r' % head)
    tap(*TABS[el])
    time.sleep(2.0)
    tap(165, 215)
    time.sleep(2.5)
    if not icons(cap()):
        raise SystemExit('detail popup did not open for %s' % el)


def all_elements(els):
    for el in els:
        out = OUT_DIR / ('%s.jsonl' % el)
        open_first(el)
        print('== %s full pass' % el, flush=True)
        run(400, out)
        open_first(el)
        print('== %s fill pass' % el, flush=True)
        run(400, out, fill=True)


if __name__ == '__main__':
    if sys.argv[1] == 'a2':
        for el in sys.argv[2:] or ['Fire', 'Water', 'Wind', 'Light', 'Dark']:
            open_first(el)
            print('== %s 2A pass' % el, flush=True)
            run_a2(400, OUT_DIR / ('%s-a2.jsonl' % el))
        raise SystemExit
    if sys.argv[1] == 'all':
        all_elements(sys.argv[2:] or ['Water', 'Wind', 'Light', 'Dark'])
        raise SystemExit
    args = [a for a in sys.argv[1:] if a != '--fill']
    run(int(args[0]), args[1] if len(args) > 1 else OUT_DIR / 'collected.jsonl', fill='--fill' in sys.argv)
