"""설계 34 §7.13 A3 — 예전 판독으로 기록된 리플레이 드래프트를 남은 팝업 사진으로 실전 규칙으로 다시 읽어 고침.

사용자 2026-12-03 "데이터 분석이나 처리가 이상하면 절대 안 돼". 12-03 15:26까지 리플레이 판독기(replay_watch.py,
replay_drafts.py)는 rta_local.portraits.scores()의 1등만 썼음 → 같은 그림의 다른 속성(콜라보 슈타르크·예니퍼·노바라·젠이츠 …)을
가끔 틀리고, 그림이 같은 쌍(벨제뷔트 23115 / 23215)은 실전 판독(identify: 월드아레나 픽률 높은 쪽)과 다른 cid가 됨.
지금 판독기는 실전과 같은 동점 규칙(portraits.resolve)을 쓰고 기록에 'reader': 'resolve'를 남김.

이 도구(학습 주기 replay_learn → tools/ml/loop.py가 extract 전에 실행, 손으로도 실행 가능):
 1) 'reader'가 없는 기록(예전 판독)마다 남은 사진을 다시 읽음
      qa-native/replay-popups/<key>.jpg   (replay_watch, 화면 960x540 — 닫기 버튼으로 팝업 위치 찾음)
      qa-native/replay-drafts/<key>.jpg   (replay_drafts, 1920x1080 화면의 [440:760, 420:1240] 조각)
    칸마다 scores() → portraits.popup_pick() (같은 가족 변형 동점은 칸 전체 색 배치, 아니면 resolve; 점수 .85 미만은 None,
    판독기와 같음)를 기록된 cid와 비교:
      same      같음
      variant   칸 전체 색 규칙('tile')이 고른 같은 몬스터의 다른 속성, 또는 그림 쌍('twin') → 고침
                (밴 칸은 어둡게 그려져 검사하지 않음; 얼굴 색 'hue'·'clear'만 다른 것은 줄인 사진 탓일 수 있어 conflict)
      ambiguous 다시 읽은 결과가 같은 몬스터 속성끼리 동점(색으로도 못 가름) → 그 판은 학습에서 뺌
      conflict  다른 몬스터로 읽힘(줄인 사진 화질 탓일 수 있음) → 기록 유지, 장부에만 남김
    사진이 없는 기록: 'no_image'. 그중 속성 오판이 실제로 나온 몬스터(장부의 variant 'from' 가족)가 들어 있으면
    'unverifiable' → 학습에서 뺌(속성이 맞는지 확인할 길이 없음).
 2) 장부 data-runtime/ml/replay-reread.jsonl (키마다 한 줄, 한 번만 검사)
 3) --apply: 원본 jsonl의 cid·이름을 고치고 'reader': 'resolve-reread'(검사 끝) 표시 — 수집기가 한 줄씩 덧붙이는 파일이라
    고친 내용을 먼저 만들고 두 번의 이름 바꾸기로 바꿔 끼움(그 사이 새로 붙은 줄은 이어 붙임, os.rename은 덮어쓰지 않으므로 줄 손실 없음).
    파생 data-runtime/ml/replays/<key>.json: 드래프트만 있는 판은 고친 기록으로 다시 만들고, 전투 기록(녹화는 지워졌을 수
    있음)은 바뀐 cid가 그 판에 한 번만 나오고 새 cid가 없을 때만 문자열 치환, 아니면 빼둠.
    학습에서 뺄 판(ambiguous/unverifiable/치환 불가)은 data-runtime/ml/replays-excluded/로 옮기고 extract.py가 다시 만들지 않음.
사용법: .venv/Scripts/python.exe -X utf8 tools/ml/replay_reread.py [--apply] [--limit N]
"""
import json
import os
import shutil
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
RT = ROOT / 'data-runtime'
SOURCES = ('replay-focus.jsonl', 'replay-drafts.jsonl')
LEDGER = RT / 'ml' / 'replay-reread.jsonl'
REPLAYS = RT / 'ml' / 'replays'
EXCLUDED = RT / 'ml' / 'replays-excluded'
LEFT = [(508, 614), (608, 566), (704, 566), (608, 668), (704, 668)]        # replay_watch.py 팝업 칸(1920x1080)
RIGHT = [(1152, 614), (956, 566), (1052, 566), (956, 668), (1052, 668)]
H = 40
MIN_SCORE = .85                                                              # replay_watch.read_side와 같음
DROP = ('ambiguous', 'unverifiable')       # 학습 제외 판정
NL, BNL = chr(10), bytes([10])
FINAL = ('popup2', 'resolve-reread', 'top1-noimage')   # 지금 판독기(popup_pick, 12-03 16:0x) 또는 이미 다시 읽은 기록


def jl(p):
    out = []
    if p.exists():
        for line in p.read_text(encoding='utf8').splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def ledger():
    return {r['key']: r for r in jl(LEDGER)}


def excluded_keys():
    """학습에서 뺄 판 키(extract.py가 씀)"""
    return {k for k, r in ledger().items() if r.get('status') in DROP or r.get('derived') == 'excluded'}


def low_priority():
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == 'nt' else 10)
    except Exception:
        pass


def image(key):
    """(1920x1080 RGB 배열, dy) 또는 (None, None)"""
    import cv2
    import numpy as np
    from PIL import Image
    p = ROOT / 'qa-native/replay-popups' / (key + '.jpg')
    if p.exists():
        im = np.asarray(Image.open(p).convert('RGB').resize((1920, 1080), Image.BICUBIC))
        tpl = np.asarray(Image.open(ROOT / 'tools/claude/replay_popup_close.png').convert('RGB'))
        _, sc, _, loc = cv2.minMaxLoc(cv2.matchTemplate(np.ascontiguousarray(im[150:1000, 1200:1340]), tpl,
                                                        cv2.TM_CCOEFF_NORMED))
        return (im, loc[1] + 150 + 25 - 365) if sc >= .7 else (None, None)
    p = ROOT / 'qa-native/replay-drafts' / (key + '.jpg')
    if p.exists():
        crop = np.asarray(Image.open(p).convert('RGB'))
        im = np.zeros((1080, 1920, 3), np.uint8)
        im[440:440 + crop.shape[0], 420:420 + crop.shape[1]] = crop[:320, :820]
        return im, 0
    return None, None


def fam(c):
    return str(c)[:-1] if c else None


def check(rec):
    """기록 하나를 사진으로 다시 읽은 장부 줄"""
    import numpy as np
    from rta_local.portraits import popup_pick, scores
    im, dy = image(rec['key'])
    row = {'key': rec['key'], 'src': rec['_src'], 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'image': im is not None}
    if im is None:
        row['status'] = 'no_image'
        return row
    fixes, amb, conflict = [], [], []
    for side, pts in (('left', LEFT), ('right', RIGHT)):
        for i, (x, y) in enumerate(pts):
            p = (rec.get(side) or [{}] * 5)[i]
            old = p.get('cid')
            if not old or p.get('banned'):
                continue                  # 밴 칸은 어둡게 그려져 색으로 속성을 확인할 수 없음 → 기록 유지
            tile = np.ascontiguousarray(im[y + dy - H:y + dy + H, x - H:x + H])
            ranked = scores(tile)
            best, rule = popup_pick(tile, ranked)
            new = str(best[1]) if best and best[0] >= MIN_SCORE else None
            if new == old:
                continue
            slot = {'side': side, 'idx': i, 'from': old, 'to': new, 'rule': rule,
                    'top': [[round(float(s), 3), str(c), round(float(h), 3)] for s, c, _, h in ranked[:3]]}
            if new and rule in ('tile', 'twin') and (fam(new) == fam(old) or rule == 'twin'):
                fixes.append(slot)        # 칸 전체 색(눈 확인 21/21) 또는 그림 쌍 → 고침. 얼굴 색(hue)·줄인 사진 1등 차이는 conflict
            elif new is None and rule == 'ambiguous' and any(fam(c) == fam(old) for _, c, _, _ in ranked[:3]
                                                              if str(c) != old):
                amb.append(slot)
            else:
                conflict.append(slot)
    row.update({'fixes': fixes, 'ambiguous': amb, 'conflict': conflict,
                'status': 'ambiguous' if amb else 'variant' if fixes else 'same'})
    return row


def scan(limit=None):
    """'reader' 없는 기록 중 장부에 없는 것만 검사 → 장부에 덧붙임"""
    led = ledger()
    todo = []
    for name in SOURCES:
        for r in jl(RT / name):
            if r.get('reader') not in FINAL and r['key'] not in led:
                r['_src'] = name
                todo.append(r)
                led[r['key']] = None
    if limit:
        todo = todo[:limit]
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    c = Counter()
    for k, r in enumerate(todo):
        row = check(r)
        c[row['status']] += 1
        with open(LEDGER, 'a', encoding='utf8') as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + '\n')
        if (k + 1) % 100 == 0:
            print(time.strftime('%H:%M:%S'), 'reread', k + 1, '/', len(todo), dict(c), flush=True)
    return c


# 사진으로 다시 읽은 칸 중 이 비율 이상(2칸 이상) 칸 전체 색으로 속성이 고쳐진 가족 → 사진 없는 판은 확인 불가(학습 제외).
# 16:2x: .03이면 슈타르크(2/48 = 4%)까지 들어가 사진 없는 판 수백 개가 빠짐 — 대응표의 표본 오차(±10%p)보다 훨씬 작은
# 잡음을 없애려고 표본을 버리는 셈이라 .10(노바라·메구미처럼 자주 틀리는 가족만).
CONFUSABLE_RATE = .10


def records():
    recs = {}
    for name in SOURCES:
        for r in jl(RT / name):
            recs.setdefault(r['key'], r)
    return recs


def confusable(led, recs=None):
    """{가족: (고친 칸, 사진으로 확인한 칸)} 중 오판률이 CONFUSABLE_RATE 이상인 가족(cid 끝자리 뺀 것)"""
    recs = records() if recs is None else recs
    fixed, seen = Counter(), Counter()
    for k, row in led.items():
        if not row.get('image'):
            continue
        for f in row.get('fixes') or []:
            if f.get('rule') not in ('twin', 'twin-revert'):   # 그림 쌍은 정해진 대응(twin_map)으로 고침 — 확인 불가 아님
                fixed[fam(f['from'])] += 1
        for s in ('left', 'right'):
            for p in (recs.get(k) or {}).get(s) or []:
                c = p.get('reread_from') or p.get('cid')
                if c:
                    seen[fam(c)] += 1
    return {f: (n, seen[f]) for f, n in fixed.items() if n >= 2 and n >= CONFUSABLE_RATE * max(1, seen[f])}


def twin_map(led):
    """그림이 똑같은 쌍: 예전 판독(1등)이 늘 적던 cid → 실전 판독(resolve 'twin', 월드아레나 픽률 높은 쪽)이 쓰는 cid.
    사진으로 다시 읽은 칸에서 한 방향으로만 나온 것만, 그리고 아이콘이 정말 같은 그림인 쌍만(12-03 18:4x: 이노스케 물→풍이
    얼굴 띠만 같은데 그림 쌍으로 잡혀 사진 없는 판 27칸에 퍼졌음 — portraits.same_picture)."""
    from rta_local.portraits import same_picture
    pairs = defaultdict(set)
    for row in led.values():
        if row.get('image'):
            for f in row.get('fixes') or []:
                if f.get('rule') == 'twin' and same_picture(f['from'], f['to']):
                    pairs[f['from']].add(f['to'])
    return {a: next(iter(b)) for a, b in pairs.items() if len(b) == 1}


def false_twins():
    """{(key, side, idx)}: 그림 쌍 규칙('twin' 사진 판독, 'twin-map' 사진 없는 판 대응)으로 바꿨지만 두 아이콘이 다른 그림인 칸.
    장부 모든 줄에서 찾음(마지막 줄만 보면 나중 줄에 가려짐)."""
    from rta_local.portraits import same_picture
    out = set()
    for row in jl(LEDGER):
        for f in row.get('fixes') or []:
            if f.get('rule') in ('twin', 'twin-map') and not same_picture(f['from'], f['to']):
                out.add((row['key'], f['side'], f['idx']))
    return out


def twin_fixes(r, tmap):
    return [{'side': s, 'idx': i, 'from': p.get('cid'), 'to': tmap[p.get('cid')], 'rule': 'twin-map'}
            for s in ('left', 'right') for i, p in enumerate(r.get(s) or []) if p.get('cid') in tmap]


def verdicts(led):
    """키 → 판정. 사진으로 다시 읽은 판은 읽은 그대로(same/variant/ambiguous). 사진 없는 판(다시 판정 가능):
    오판이 잦은 가족이 있으면 unverifiable(학습 제외), 그림 쌍 cid가 있으면 twin_map(정해진 대응으로 고침), 아니면 no_image."""
    recs = records()
    fams = confusable(led, recs)
    tmap = twin_map(led)
    out = {}
    for k, row in led.items():
        if row.get('image'):
            out[k] = row.get('scan_status') or row.get('status')
            continue
        r = recs.get(k) or {}
        cids = [p.get('reread_from') or p.get('cid') for s in ('left', 'right') for p in r.get(s) or []]
        if any(fam(c) in fams for c in cids if c):
            out[k] = 'unverifiable'
        elif any(c in tmap for c in cids):
            out[k] = 'twin_map'
        else:
            out[k] = 'no_image'
    return out, fams


def fix_record(r, row):
    """원본 기록의 cid·이름 고침(같은 칸만), 검사 끝 표시"""
    if row and row.get('fixes'):
        kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
        for f in row['fixes']:
            p = r[f['side']][f['idx']]
            if p.get('cid') != f['from']:
                continue
            p['cid'] = f['to']
            m = kb.get(f['to']) or {}
            p['name'] = m.get('name_ko') or m.get('name') or p.get('name')
            if f.get('rule') == 'twin-revert':
                p.pop('reread_from', None)          # 원래 판독으로 되돌림
            else:
                p['reread_from'] = f['from']
            row_key = 'bottom' if f['side'] == 'left' else 'top'     # replay_watch.record: 왼쪽 → bottom, 오른쪽 → top
            for k, v in (r.get('slots') or {}).items():
                if k.startswith(row_key) and v.get('cid') == f['from']:
                    v['cid'] = f['to']
    if row:
        # 'resolve-reread' = 사진으로 다시 읽음, 'top1-noimage' = 사진 없어 예전 판독(그림 쌍만 정해진 대응으로 고침;
        # 오판 가족이 있으면 reread=unverifiable). 다시 판정해 제외가 풀리면 reread 표시도 지움.
        r['reader'] = 'resolve-reread' if row.get('image') else 'top1-noimage'
        if row.get('status') in DROP:
            r['reread'] = row['status']
        else:
            r.pop('reread', None)
    return r


def rewrite(path, fix):
    """수집기가 'a'로 한 줄씩 덧붙이는 파일을 줄 손실 없이 다시 씀. 다시 쓴 내용을 먼저 만들어 두고, 원본은 두 번의 이름
    바꾸기 사이(마이크로초)만 없음(16:1x: 처음 판은 읽고 고치는 몇 초 동안 없었음 — 읽는 쪽은 모두 exists()로 확인하지만 짧게).
    그 사이 덧붙은 줄은 이어 붙이고, os.rename은 덮어쓰지 않으므로 새로 생긴 파일도 접어 넣고 다시 시도."""
    old, new, tail = (path.with_name(path.name + s) for s in ('.rewrite-old', '.rewrite-new', '.rewrite-tail'))
    raw = path.read_bytes()
    out = []
    for line in raw.decode('utf8').splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.dumps(fix(json.loads(line)), ensure_ascii=False))
        except ValueError:
            out.append(line)
    new.write_text(NL.join(out) + NL, encoding='utf8')

    def append(extra):
        with open(new, 'ab') as fh:
            fh.write(extra if extra.endswith(BNL) else extra + BNL)

    def fold(src):
        extra = src.read_bytes()
        if extra:
            append(extra)
        src.unlink()
    for _ in range(400):
        try:
            os.rename(path, old)
            break
        except PermissionError:
            time.sleep(.05)
    else:
        new.unlink()
        raise RuntimeError('busy: %s' % path)
    now = old.read_bytes()
    if now[:len(raw)] != raw:                    # 누가 그 사이 파일을 바꿔 씀 → 손대지 않고 되돌림
        os.rename(old, path)
        new.unlink()
        raise RuntimeError('changed while rewriting: %s' % path)
    if len(now) > len(raw):
        append(now[len(raw):])
    for _ in range(400):
        try:
            os.rename(new, path)
            break
        except FileExistsError:                  # 그 사이 수집기가 새 파일로 한 줄 씀
            try:
                os.rename(path, tail)
            except (PermissionError, FileNotFoundError):
                time.sleep(.05)
                continue
            fold(tail)
    else:
        raise RuntimeError('could not put back %s (left as %s, original %s)' % (path, new, old))
    old.unlink()


def patch_derived(key, row, rec, status):
    """data-runtime/ml/replays/<key>.json 고침 → 'patched' / 'rebuilt' / 'excluded' / 'none'"""
    import importlib.util
    out = REPLAYS / ('%s.json' % key)
    EXCLUDED.mkdir(parents=True, exist_ok=True)
    restored = False
    if not out.exists() and status not in DROP and (EXCLUDED / out.name).exists():
        shutil.move(str(EXCLUDED / out.name), str(out))      # 다시 판정해 제외가 풀린 판
        restored = True
    if not out.exists():
        return 'none'
    if status in DROP:
        shutil.move(str(out), str(EXCLUDED / out.name))
        return 'excluded'
    fixes = (row or {}).get('fixes') or []
    if not fixes:
        return 'restored' if restored else 'none'
    d = json.loads(out.read_text(encoding='utf8'))
    if d.get('kind') == 'draft':
        spec = importlib.util.spec_from_file_location('extract_rr', ROOT / 'tools/ml/extract.py')
        ex = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ex)
        nd = ex.draft_of(rec.get('left') or [], rec.get('right') or [], rec.get('left_result'))
        if not nd:
            shutil.move(str(out), str(EXCLUDED / out.name))
            return 'excluded'
        d['draft'] = nd
        out.write_text(json.dumps(d, ensure_ascii=False), encoding='utf8')
        return 'rebuilt'
    s = json.dumps(d, ensure_ascii=False)
    for f in fixes:
        a, b = '"%s"' % f['from'], '"%s"' % f['to']
        in_draft = sum(1 for side in ('first', 'second') for p in d['draft'][side] if p.get('cid') == f['from'])
        if in_draft != 1 or b in s:
            shutil.move(str(out), str(EXCLUDED / out.name))
            return 'excluded'
        s = s.replace(a, b)
    out.write_text(s, encoding='utf8')
    return 'patched'


def _extract():
    import importlib.util
    spec = importlib.util.spec_from_file_location('extract_rr', ROOT / 'tools/ml/extract.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    return ex


def repair_turns(recs=None):
    """12-03 18:5x (설계 34 §7.13): 원본을 고친 뒤 extract가 만든 전투 기록은 팀·상태가 새 cid인데 행동은 녹화 때의 예전 cid
    (63개, 그중 3개는 편도 None → 학습·평가 단계가 17:20부터 실패). 녹화는 지워졌으므로 기록 안에서 고침:
    행동 주체가 상태에 없는 턴이 있는 판 → 원본 기록의 reread_from으로 예전 cid → 지금 cid(extract.remap_cids와 같은 규칙),
    편이 비었으면 주체의 편. 고칠 수 없으면(같은 몬스터 두 마리 등) 학습에서 뺌. → Counter"""
    ex = _extract()
    recs = records() if recs is None else recs
    c = Counter()
    for f in sorted(REPLAYS.glob('*.json')):
        try:
            d = json.loads(f.read_text(encoding='utf8'))
        except ValueError:
            continue
        if d.get('kind') != 'battle' or not d.get('turns'):
            continue
        units = set(d['turns'][0].get('state') or {})
        if all(t.get('actor') in units and t.get('side') in ('first', 'second') for t in d['turns']):
            continue
        nt = ex.remap_cids(d['turns'], units, ex.reread_map(recs.get(d.get('key')) or {}))
        if nt is not None:
            for t in nt:
                if t.get('side') not in ('first', 'second') and t.get('actor') in t['state']:
                    t['side'] = t['state'][t['actor']]['side']
        if nt is None or any(t.get('actor') not in units or t.get('side') not in ('first', 'second') for t in nt):
            EXCLUDED.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(EXCLUDED / f.name))
            with open(LEDGER, 'a', encoding='utf8') as fh:
                fh.write(json.dumps({'key': d.get('key'), 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'status': 'unverifiable',
                                     'scan_status': 'turn_cid_mismatch', 'derived': 'excluded', 'fixes': [],
                                     'image': bool((ledger().get(d.get('key')) or {}).get('image'))}, ensure_ascii=False) + NL)
            c['excluded'] += 1
            continue
        d['turns'] = nt
        tmp = f.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf8')
        tmp.replace(f)
        c['repaired'] += 1
    return c


def apply():
    """장부대로 원본·파생 고침. 학습 주기(replay-learn.lock) 중에는 하지 않음 — 호출하는 쪽(loop.py)이 그 안에서 부름"""
    turns_fixed = repair_turns()           # 먼저: 행동 cid를 지금 기록과 맞춤(그래야 아래 되돌림·치환이 한 번에 맞음)
    led = ledger()
    st, fams = verdicts(led)
    tmap = twin_map(led)
    bad = false_twins()
    stamp = time.strftime('%Y%m%d-%H%M')
    recs, rows = {}, {}

    def wanted(r):
        """이 기록에 할 일이 있으면 (장부 줄 + 판정 + 고칠 칸)"""
        k = r.get('key')
        if k not in led:
            return None
        row = dict(led[k])
        row['scan_status'] = row.get('scan_status') or row.get('status')
        row['status'] = st.get(k, row.get('status'))
        rv = [{'side': s, 'idx': i, 'from': p.get('cid'), 'to': p['reread_from'], 'rule': 'twin-revert'}
              for s in ('left', 'right') for i, p in enumerate(r.get(s) or []) if p.get('reread_from') and (k, s, i) in bad]
        if rv:                                                  # 가짜 그림 쌍으로 바꾼 칸 → 원래 판독(12-03 18:4x)
            row['fixes'] = rv
            if row.get('image'):
                row['status'] = row['scan_status'] = 'ambiguous'   # 지금 규칙(popup_pick)으로는 판단 못 함 → 학습 제외
            return row
        if r.get('reader') not in FINAL:                       # 처음 적용
            if not row.get('image'):
                row['fixes'] = twin_fixes(r, tmap) if row['status'] == 'twin_map' else []
            return row
        if r.get('reader') == 'top1-noimage':                  # 사진 없는 판 다시 판정(제외 풀림·그림 쌍)
            fx = twin_fixes(r, tmap) if row['status'] == 'twin_map' else []
            if fx or r.get('reread') != (row['status'] if row['status'] in DROP else None):
                row['fixes'] = fx
                return row
        return None
    for name in SOURCES:
        p = RT / name
        if not any(wanted(r) for r in jl(p)):
            continue
        shutil.copy2(p, p.with_name(p.name + '.bak-' + stamp))

        def fix(r):
            row = wanted(r)
            if row:
                r = fix_record(r, row)
                recs[r['key']], rows[r['key']] = r, row
            return r
        rewrite(p, fix)
    c = Counter()
    with open(LEDGER, 'a', encoding='utf8') as fh:
        for k, r in recs.items():
            row = rows[k]
            res = patch_derived(k, row, r, row['status'])
            c[(row['status'], res)] += 1
            fh.write(json.dumps({'key': k, 'src': row.get('src'), 'at': time.strftime('%Y-%m-%d %H:%M:%S'),
                                 'status': row['status'], 'scan_status': row['scan_status'], 'derived': res,
                                 'fixes': row.get('fixes') or [], 'ambiguous': row.get('ambiguous') or [],
                                 'image': row.get('image')}, ensure_ascii=False) + '\n')
    return {'applied': len(recs), 'turns': dict(turns_fixed), 'confusable_families': sorted(fams),
            'by': {'%s/%s' % k: v for k, v in sorted(c.items(), key=lambda x: -x[1])}}


def summary():
    """관리자 탭·보고용 집계"""
    led = ledger()
    st, fams = verdicts(led)
    c = Counter(st.values())
    fixes = Counter('%s→%s' % (f['from'], f['to']) for r in led.values() for f in r.get('fixes') or []
                    if f.get('rule') != 'twin-revert')
    reverted = sum(1 for r in led.values() for f in r.get('fixes') or [] if f.get('rule') == 'twin-revert')
    return {'checked': len(led), 'status': dict(c), 'slot_fixes': sum(fixes.values()), 'reverted': reverted,
            'top_fixes': fixes.most_common(12), 'confusable_families': sorted(fams)}


def main():
    low_priority()
    limit = int(sys.argv[sys.argv.index('--limit') + 1]) if '--limit' in sys.argv else None
    c = scan(limit)
    print('scan', dict(c), flush=True)
    if '--apply' in sys.argv:
        print('apply', json.dumps(apply(), ensure_ascii=False), flush=True)
    print(json.dumps(summary(), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
