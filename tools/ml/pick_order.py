"""설계 34 §7.13 B — 리플레이 녹화마다 픽 화면이 채워지는 순서로 '왼쪽 = 선픽, 칸 위치 = 픽 순서'를 확인(상시 검사).

12-03 15:20 검증(qa-native/draft-audit-20261203/a1_pick_screen.py): 픽 화면부터 시작한 녹화 78/78이 1픽 = 왼쪽 단독 칸,
라운드 [L0][오른쪽 안쪽 Ra·Rc][왼쪽 바깥 La·Lc][오른쪽 바깥 Rb·Rd][왼쪽 안쪽 Lb·Ld][R0] (extract.py LEFT/RIGHT_PICK_NO와 같음).
녹화는 학습 기록을 만든 뒤 지워지므로 extract.py가 지우기 전에 이 검사를 한 번 하고 결과를 기록(ML 기록 'pick_check')에 남김.
  ok        순서가 가정과 같음
  order_bad 10칸이 다 찼는데 가정한 순서와 다름 → response_pick.load()가 그 판 드래프트를 쓰지 않음
  unknown   녹화가 빈 픽 화면에서 시작하지 않았거나(늦게 시작) 50초 안에 다 안 참 → 판단 보류(쓰임)
기준 화면: data-reference/replay-pick-empty.jpg (빈 픽 화면, 녹화 3291992a2aa5 첫 장, 960x540).
"""
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
REF = ROOT / 'data-reference/replay-pick-empty.jpg'
SLOTS = {'L0': (163, 304), 'La': (256, 257), 'Lb': (349, 257), 'Lc': (256, 350), 'Ld': (349, 350),
         'Ra': (610, 257), 'Rb': (703, 257), 'Rc': (610, 350), 'Rd': (703, 350), 'R0': (796, 304)}
EXPECTED = [['L0'], ['Ra', 'Rc'], ['La', 'Lc'], ['Rb', 'Rd'], ['Lb', 'Ld'], ['R0']]
HALF, STEADY, FILL_DIFF, EMPTY_DIFF, MAX_FRAMES = 25, 12, 25, 12, 400
_REF = {}


def _load(p):
    return np.asarray(Image.open(p).convert('RGB')).astype(np.int16)


def _patch(im, k):
    x, y = SLOTS[k]
    return im[y - HALF:y + HALF, x - HALF:x + HALF]


def _ref():
    if not _REF:
        im = _load(REF)
        _REF.update({k: _patch(im, k) for k in SLOTS})
    return _REF


def check(folder):
    """{'status': ok/order_bad/unknown, 'why', 'first'} for a recording folder (f*.jpg)"""
    frames = sorted(Path(folder).glob('f*.jpg'))
    if not frames:
        return {'status': 'unknown', 'why': 'no_frames'}
    ref = _ref()
    first = _load(frames[0])
    if first.shape[:2] != (540, 960) or any(float(np.abs(_patch(first, k) - ref[k]).mean()) >= EMPTY_DIFF for k in SLOTS):
        return {'status': 'unknown', 'why': 'not_pick_screen_start'}
    runs = {k: 0 for k in SLOTS}
    picked = {}
    for i, f in enumerate(frames[:MAX_FRAMES]):          # 8장/초, 50초면 픽 화면은 끝남
        im = _load(f)
        for k in SLOTS:
            if float(np.abs(_patch(im, k) - ref[k]).mean()) > FILL_DIFF:
                runs[k] += 1
                if runs[k] == STEADY and k not in picked:
                    picked[k] = i - STEADY + 1
            else:
                runs[k] = 0
        if len(picked) == 10 and min(runs.values()) >= STEADY:
            break
    if len(picked) < 10:
        return {'status': 'unknown', 'why': 'incomplete'}
    last = [max(picked[k] for k in r) for r in EXPECTED]
    start = [min(picked[k] for k in r) for r in EXPECTED]
    ok = all(last[j] <= start[j + 1] for j in range(len(EXPECTED) - 1))
    return {'status': 'ok' if ok else 'order_bad', 'first': min(picked, key=picked.get)}
