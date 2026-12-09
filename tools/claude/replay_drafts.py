"""2026-11-29 user: "월드아레나 관전 -> 리플레이 (심판자 3등급 이상) … 정보를 누르면 픽 … 옥절이 없는 빛·암 몬스터가 든 경기는
안 봐도 됨, 50경기 밴픽을 지켜봐서 공부".

Runs on 옥절 (account2, 127.0.0.1:16416) with its management paused and the World Arena replay list open
(filter 등급별 + 심판자 3 teal stars, 결과 미리보기 ON). For each visible row: tap 정보, capture the popup, read
picks in draft order (single + pairs per side), ban (grey portrait), leader ('L' badge), WIN/LOSE, close; refresh,
repeat until N new matches are accepted. Matches containing a light/dark monster 옥절 does not own are skipped.
Output: data-runtime/replay-drafts.jsonl (one JSON per match) and evidence images under qa-native/replay-drafts/.

Usage: .venv/Scripts/python.exe -X utf8 -u tools/claude/replay_drafts.py 50 [account2|account3]
2026-11-29 15:55 user: 희옥(account3)도 같은 수집을 병행 — the serial follows the account; the light/dark filter is
always 옥절's roster (the study target). Both accounts append to the same jsonl (dedup by key, 'by' = collector).
"""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local.portraits import popup_pick, scores  # noqa: E402

ADB = 'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'
ACCOUNT = sys.argv[2] if len(sys.argv) > 2 else 'account2'
SERIAL = {'account1': '127.0.0.1:16384', 'account2': '127.0.0.1:16416', 'account3': '127.0.0.1:16448'}[ACCOUNT]
OUT = ROOT / 'data-runtime/replay-drafts.jsonl'
SHOTS = ROOT / 'qa-native/replay-drafts'
SHOTS.mkdir(parents=True, exist_ok=True)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 50
INFO_Y = (435, 660, 885)
INFO_X = 1348
CLOSE = (1268, 368)
REFRESH = (1636, 264)
# portrait centres in the result-preview popup (1920x1080), draft order: single first, then the pairs
LEFT = [(508, 614), (608, 566), (704, 566), (608, 668), (704, 668)]
RIGHT = [(1152, 614), (956, 566), (1052, 566), (956, 668), (1052, 668)]
H = 40

kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
owned = {str(c) for c in json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']}
owned |= {str(u['master']) for u in json.loads((ROOT / 'data-runtime/account2-wa-builds.json').read_text(encoding='utf8'))['units']}
owned |= {str(c) for c in json.loads((ROOT / 'data-reference/target-traits.json').read_text(encoding='utf8')).get('owned', {}).get('account2', [])}


def adb(*a):
    return subprocess.run([ADB, '-s', SERIAL, *a], capture_output=True)


def tap(x, y):
    adb('shell', 'input', 'tap', str(x), str(y))


def shot():
    return np.asarray(Image.open(__import__('io').BytesIO(adb('exec-out', 'screencap', '-p').stdout)).convert('RGB'))


def read_side(im, centres):
    out = []
    for x, y in centres:
        crop = im[y - H:y + H, x - H:x + H]
        ranked = scores(crop)
        # 2026-12-03 (design 34 §7.13 A1): scores()[0] misread collab elemental variants (슈타르크 불 for 풍 …) — use the
        # live reader's near-tie rule (colour, then picture twins by World Arena pick rate); ambiguous -> None (skipped)
        # 2026-12-03 15:5x (§7.13 A6): same-family variant ties (collab: same face, other background/clothes) by the whole
        # tile's colour layout, the rest by resolve()
        best, _rule = popup_pick(crop, ranked)
        cid, sc = (str(best[1]), round(float(best[0]), 3)) if best else (None, round(float(ranked[0][0]), 3) if ranked else 0)
        sat = float((crop.max(2).astype(int) - crop.min(2)).mean())
        badge = im[y + 16:y + 42, x - 42:x - 14].astype(int)
        red = float(((badge[..., 0] > 170) & (badge[..., 1] < 90) & (badge[..., 2] < 90)).mean())
        out.append({'cid': cid if sc >= .85 else None, 'score': sc, 'banned': sat < 32, 'leader': red > .25,
                    'name': (kb.get(cid) or {}).get('name_ko') or (kb.get(cid) or {}).get('name') if cid else None})
    return out


def result_side(im, x):
    """WIN label is yellow, LOSE red-orange (popup header at y~490)."""
    reg = im[478:504, x - 45:x + 45].astype(int)
    txt = reg[(reg.max(2) > 180)]
    if not len(txt):
        return None
    r, g = txt[:, 0].mean(), txt[:, 1].mean()
    return 'win' if g > .75 * r else 'lose'


seen = set()


def reload_seen():
    if OUT.exists():
        for line in OUT.read_text(encoding='utf8').splitlines():
            try:
                seen.add(json.loads(line)['key'])
            except Exception:
                pass


if OUT.exists():
    for line in OUT.read_text(encoding='utf8').splitlines():
        try:
            seen.add(json.loads(line)['key'])
        except Exception:
            pass
accepted = skipped = 0
print(time.strftime('%H:%M:%S'), 'start, already', len(seen), flush=True)
idle_rounds = 0
while accepted < N and idle_rounds < 40:
    new_this_round = 0
    for y in INFO_Y:
        tap(INFO_X, y); time.sleep(1.6)
        im = shot()
        left, right = read_side(im, LEFT), read_side(im, RIGHT)
        tap(*CLOSE); time.sleep(.8)
        ids = [p['cid'] for p in left + right]
        if sum(1 for i in ids if i) < 8:
            continue  # popup not open / unreadable
        key = hashlib.sha1(json.dumps(ids).encode()).hexdigest()[:12]
        reload_seen()  # the other collector may have written it meanwhile
        if key in seen:
            continue
        seen.add(key); new_this_round += 1
        ld = [p for p in left + right if p['cid'] and (kb.get(p['cid']) or {}).get('element') in ('Light', 'Dark')
              and p['cid'] not in owned]
        # 2026-12-03 (설계 34 §7.13 A3/A6): 'reader' = 판독 규칙('popup2' = popup_pick, 16:0x; 없거나 'resolve'면 다시 읽음)
        rec = {'key': key, 'by': ACCOUNT, 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'reader': 'popup2', 'left': left, 'right': right,
               'left_result': result_side(im, 508), 'right_result': result_side(im, 1144),
               'skipped_light_dark': [p['name'] for p in ld]}
        if ld:
            skipped += 1
        else:
            accepted += 1
            Image.fromarray(im[440:760, 420:1240]).save(SHOTS / ('%s.jpg' % key), quality=85)
        with open(OUT, 'a', encoding='utf8') as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
        print(time.strftime('%H:%M:%S'), ACCOUNT, 'accepted' if not ld else 'skip', accepted, '/', N,
              ' '.join(p['name'] or '?' for p in left), 'vs', ' '.join(p['name'] or '?' for p in right),
              rec['left_result'], ('skip:' + ','.join(rec['skipped_light_dark'])) if ld else '', flush=True)
    idle_rounds = idle_rounds + 1 if not new_this_round else 0
    tap(*REFRESH); time.sleep(20 if not new_this_round else 4)
print(time.strftime('%H:%M:%S'), 'DONE accepted', accepted, 'skipped', skipped, flush=True)
