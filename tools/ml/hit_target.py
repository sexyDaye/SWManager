"""설계 34 §7.15 B1 (2026-12-03 20:4x) — 녹화 프레임의 피격 표시로 단일 대상 공격의 대상 찾기.

체력 기준 라벨(창 안에서 체력이 3% 이상 준 적이 1명)은 단일 대상 공격 턴의 39%를 버리고(피해 0: 3% 미만 피해·빗맞음 0·
연출 중 체력바 공백), 남는 것도 약 9%가 틀림(다음 턴으로 넘친 피해). 맞은 유닛 위에는 피해 숫자·'빗맞음'이 노랑·주황 칠 +
진한 테두리 글자로 잠깐 뜸 → 턴 시작 직전 프레임 대비 새로 생긴 '테두리 옆 노랑' 픽셀이 가장 많이 잠깐 솟은 적 = 대상.

검증(`qa-native/b1-target-20261203/`): 개발 13판에서 설정을 고르고 떼어 둔 20판 — 체력 정답과 89.7%, 불일치 6턴 눈 확인
5턴은 이쪽이 맞음(눈 기준 57/58), 피해 0 턴 50.5% 판정.

targets(key, slots, log_rows, folder, turns, alive=None) -> {turn index: (cid, score)}
  turns: [{t, actor, slot, passive, ...}] (시간 순, 패시브 제외 행동 턴만 판단), alive(cid, t) -> 그 시각 살아 있나(없으면 모두)
읽기만 하고, 이미지 캐시는 이 함수 안에서만(호출이 끝나면 버림).
"""
import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
W, H = 1000, 562
FLOOR = .002          # 가장 큰 적의 (최대 − 중앙값) 최소
MARGIN = .3           # 1등이 2등보다 이만큼(1등 점수 비율) 커야 판정
LAG0, LAG1 = .2, .2   # 창 [t0 + LAG0, 다음 행동 턴 + LAG1]
HOME_TOL = 12         # 체력바가 집 자리(녹화 전체 중앙값)에서 이 안이면 '보통 화면'
NORMAL_MIN = 4        # 보통 화면 = 집 자리 체력바 4개 이상(스킬 연출 확대 화면 제외)
_K5 = np.ones((5, 5), np.uint8)


@lru_cache(maxsize=1)
def _kb():
    return json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']


def single_target(cid, slot):
    """진짜 단일 대상 공격만: 광역 아님 · 배수 > 0 · 설명에 '무작위'·'모두'·'모든 적' 없음(아야 2스킬 '적 대상과 무작위 적 3명')"""
    sk = next((x for x in (_kb().get(str(cid)) or {}).get('skills', []) if str(x.get('slot')) == str(slot)), None)
    if not sk or sk.get('aoe') or not sk.get('multiplier'):
        return False
    tx = sk.get('text_ko') or ''
    return '무작위' not in tx and '모두' not in tx and '모든 적' not in tx


def _text_mask(a):
    """노랑·주황 칠 중 진한 테두리 옆 픽셀(피해 숫자·빗맞음). 번쩍이는 효과는 테두리가 없어 빠짐"""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    yellow = (r > 200) & (g > 140) & (b < 110)
    dark = cv2.dilate((a.max(axis=2) < 70).astype(np.uint8), _K5) > 0
    return yellow & dark


def _region(a, box):
    x, y, w = box
    return a[max(0, y - 45):min(H, y + 115), max(0, x - 15):min(W, x + w + 15)]


def _slot_bars(log_rows, slots):
    """slot -> [(t, x, y, w)] 녹화 로그의 체력바 위치(1000 px 기준)"""
    pos = {k: [] for k in slots}
    for r in log_rows:
        for side, x, y, w in r.get('bars') or ():
            for k, v in slots.items():
                if k.startswith(side) and v.get('x') is not None and abs(v['x'] - x) <= 25:
                    pos[k].append((r['t'], x, y, w))
    return pos


def targets(key, slots, log_rows, folder, turns, alive=None):
    folder = Path(folder)
    pos = _slot_bars(log_rows, slots)
    home = {}
    for k, pts in pos.items():
        if pts:
            xs = sorted(p[1] for p in pts); ys = sorted(p[2] for p in pts)
            home[k] = (xs[len(xs) // 2], ys[len(ys) // 2])
    normal = []
    for r in log_rows:
        if not r.get('frame') or not (folder / r['frame']).exists():
            continue
        hit = sum(1 for s, x, y, w in r.get('bars') or ()
                  if any(abs(x - home[k][0]) <= HOME_TOL and abs(y - home[k][1]) <= HOME_TOL for k in home if k.startswith(s)))
        if hit >= NORMAL_MIN:
            normal.append((r['t'], r['frame']))
    normal.sort()
    if not normal:
        return {}
    cid_slot = {v['cid']: k for k, v in slots.items() if v.get('cid')}
    cache = {}

    def img(fn):
        if fn not in cache:
            if len(cache) > 64:
                cache.clear()
            cache[fn] = np.asarray(Image.open(folder / fn).convert('RGB').resize((W, H)), dtype=np.int16)
        return cache[fn]

    def box_at(k, t):
        pts = pos.get(k) or []
        before = [p for p in pts if p[0] <= t] or pts
        if not before:
            return None
        _, x, y, w = before[-1]
        return int(x), int(y), int(w)

    out = {}
    act = [(i, t) for i, t in enumerate(turns) if not t.get('passive')]
    for j, (i, t) in enumerate(act):
        cid = str(t.get('actor'))
        if t.get('slot') not in ('1', '2', '3', '4') or cid not in cid_slot or not single_target(cid, t['slot']):
            continue
        side = cid_slot[cid].split(':')[0]
        foes = [k for k in slots if not k.startswith(side) and slots[k].get('cid')
                and (alive is None or alive(slots[k]['cid'], t['t']))]
        if len(foes) < 2:
            continue
        t0 = t['t']
        t_next = act[j + 1][1]['t'] if j + 1 < len(act) else t0 + 6
        t1 = min(t_next + LAG1, t0 + 6)
        pre = [f for f in normal if t0 - 1.5 <= f[0] <= t0 + .05]
        win = [f for f in normal if t0 + LAG0 <= f[0] <= t1]
        if not pre or not win:
            continue
        base = img(pre[-1][1])
        boxes = {k: b for k in foes for b in [box_at(k, t0)] if b}
        if len(boxes) < 2:
            continue
        bmask = {k: _text_mask(_region(base, b)) for k, b in boxes.items()}
        ser = {k: [] for k in boxes}
        for _, fn in win:
            a = img(fn)
            for k, b in boxes.items():
                m = _text_mask(_region(a, b))
                if m.shape == bmask[k].shape:
                    ser[k].append(float((m & ~bmask[k]).mean()))
        sc = sorted((((max(v) - float(np.median(v))) if v else 0.0), k) for k, v in ser.items())[::-1]
        if sc[0][0] <= FLOOR or sc[0][0] - sc[1][0] < MARGIN * sc[0][0]:
            continue
        out[i] = (slots[sc[0][1]]['cid'], round(sc[0][0], 4))
    return out
