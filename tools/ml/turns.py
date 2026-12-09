"""Design 34 §7.4-6 (2026-12-02) — turns from the replay SKILL BAR, not only from skill-name banners.

Found 12-02 09:00 on recording 79bcf2c96ee3: on every turn the replay draws the acting monster's skill icons
(3-4 squares, ~38 px at 1000 px) next to its HP bar — above it for the front row, in place of it for the back top row —
and a skill on cooldown is dimmed with the remaining turns printed on it. Matching the slot's own skill icons
(swarfarm icons, data-reference/swarfarm) in that region gives
  * the actor of every turn, also when its banner was missed or unreadable (banners: ~13 read events per replay),
  * the exact ready skills of that turn (no cooldown guessing from an incomplete turn list).
On 79bcf2c96ee3: real bar scores 0.81-0.96, every other region <= 0.65; a skill on cooldown 0.34 / brightness 0.5.

build(rec, actions) -> list of turns [{t, side(bottom|top), actor, slot, ready[], how, damage{}, new_debuffs{}}]
  how: 'bar+banner' (bar, skill read from that actor's banner), 'bar+infer' (skill = the one ready skill that is on
       cooldown at the actor's next turn; '1' when none went on cooldown), 'bar' (skill unknown), 'banner' (no bar seen)
Passive banners stay as separate rows {passive: True}.
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools' / 'claude'))
from rta_local import skill_banner as sb  # noqa: E402

REC = ROOT / 'qa-native' / 'replay-rec'
LOGS = ROOT / 'data-runtime' / 'replay-rec'
SIZES = (36, 38, 40)
BAR_MIN = .75          # second-best icon score of a slot = its skill bar is shown
READY_MIN = .60        # an icon on cooldown is dimmed and carries a number (0.34 on 79bcf2c96ee3)
SAME_TURN = 1.0        # frames of one bar closer than this belong to one turn
GLOW_MIN = .25         # white ring share of the selected icon (tuned on banner-known turns, see build())
# 2026-12-02 22:00: TM_CCOEFF_NORMED ignores brightness, so a dimmed (cooldown) icon still scored >= READY_MIN when its
# number was small (d6bf1b585e03 85.1 s 손대성 skill 2: score 0.63, brightness 0.46 -> read as ready). Over 1,135 icon
# reads (score >= .6, 5 recordings) the brightness ratio (icon region / template) is bimodal: cooldown 0.35-0.55,
# ready 0.75-1.15, almost nothing between. Ready needs both.
BRIGHT_MIN = .68
BANNER_LATE = 2.5      # a banner this long after the bar left is not this turn's (build())


def _icons(cid):
    cat = sb._catalog()
    out = []
    for sid in (cat['monsters'].get(str(cid)) or {}).get('skill_ids', []):
        s = cat['skills'].get(str(sid)) or {}
        if s.get('icon_filename'):
            out.append((str(s.get('slot')), s['icon_filename'], bool(s.get('passive'))))
    return out


def glow(frame, where):
    """Share of near-white pixels in a ring just outside one icon. The skill being used gets a white glow
    border in the bar (79bcf2c96ee3 27.31 s, 화염 여의봉)."""
    x, y, s = where
    x0, y0, x1, y1 = max(0, x - 5), max(0, y - 5), min(1000, x + s + 5), min(562, y + s + 5)
    a = frame[y0:y1, x0:x1].astype(np.int16)
    if a.size == 0:
        return 0.0
    mask = np.ones(a.shape[:2], bool)
    mask[max(0, y - y0 + 3):y - y0 + s - 3, max(0, x - x0 + 3):x - x0 + s - 3] = False
    ring = a[mask]
    white = (ring.min(1) > 200) & (ring.max(1) - ring.min(1) < 45)
    return float(white.mean()) if len(ring) else 0.0


def detect(frame, bars, slots, last_y):
    """frame 1000x562 RGB uint8. -> [(slot_key, cid, top2_score, {skill_slot: (score, passive, glow, brightness)})]."""
    out = []
    for k, v in slots.items():
        cid = v.get('cid')
        if not cid:
            continue
        row = k.split(':')[0]
        near = [b for b in bars if b[0] == row and abs(b[1] - v['x']) <= 25]
        if near:
            last_y[k] = near[0][2]
        if k not in last_y:
            continue
        bx, by = v['x'], last_y[k]
        x1, y1, x2, y2 = max(0, bx - 60), max(0, by - 95), min(1000, bx + 140), min(562, by + 30)
        reg = frame[y1:y2, x1:x2]
        if reg.shape[0] < 42 or reg.shape[1] < 60:
            continue
        sc = {}
        for slot, fn, passive in _icons(cid):
            best, where, bright = -1.0, None, 0.0
            for s in SIZES:
                t = sb._icon(fn, s)
                if t is None or t.shape[0] > reg.shape[0] or t.shape[1] > reg.shape[1]:
                    continue
                _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(reg, t, cv2.TM_CCOEFF_NORMED))
                if mx > best:
                    best, where = float(mx), (loc[0] + x1, loc[1] + y1, s)
                    patch = reg[loc[1]:loc[1] + t.shape[0], loc[0]:loc[0] + t.shape[1]]
                    bright = float(patch.mean()) / max(1.0, float(t.mean()))
            sc[slot] = (best, passive, glow(frame, where) if where else 0.0, bright)
        if len(sc) < 2:
            continue
        top = sorted((v[0] for v in sc.values()), reverse=True)
        out.append((k, cid, top[1], sc))
    return out


def atb_read(frame, bars, slots):
    """{cid: attack-bar fill 0..1} from the cyan line 10-14 px under each HP bar (12-02: ~84 px when full).
    None when fewer than 3 units read (skill animation / cut-in frames read 0 everywhere)."""
    out = {}
    for side, x, y, w in bars:
        if w < 2:
            continue
        k = next((k for k, v in slots.items() if k.startswith(side) and v.get('cid') and abs(v['x'] - x) <= 25), None)
        if not k:
            continue
        full = slots[k].get('full') or 84
        best = 0
        for dy in range(10, 15):
            if y + dy >= frame.shape[0]:
                break
            row = frame[y + dy, x:x + int(full) + 2].astype(np.int16)
            best = max(best, int(((row[:, 2] > 170) & (row[:, 1] > 150) & (row[:, 0] < 170)).sum()))
        out[slots[k]['cid']] = round(min(1.0, best / float(full)), 3)
    return out if sum(1 for v in out.values() if v > .02) >= 3 else None


def bar_events(key, rec):
    """[(t_first, t_last, slot_key, cid, ready[], chosen, atb{})] from the saved frames of one recording."""
    folder = REC / key
    rows = [json.loads(l) for l in (LOGS / ('%s.jsonl' % key)).read_text(encoding='utf8').splitlines() if l.strip()]
    slots = rec['slots']
    last_y, events = {}, []
    last_atb = {}
    for r in rows:
        if 'bars' not in r:
            continue
        for side, x, y, w in r['bars']:      # keep the slot's last bar height also on frames without an image
            for k, v in slots.items():
                if k.startswith(side) and abs(v['x'] - x) <= 25:
                    last_y[k] = y
        if not r.get('frame') or not (folder / r['frame']).exists():
            continue
        im = np.asarray(Image.open(folder / r['frame']).convert('RGB').resize((1000, 562)))
        found = [d for d in detect(im, r['bars'], slots, last_y) if d[2] >= BAR_MIN]
        if not found:
            a = atb_read(im, r['bars'], slots)
            if a:
                last_atb.update(a)
            continue
        k, cid, score, sc = max(found, key=lambda d: d[2])
        ready = {s: v[0] >= READY_MIN and v[3] >= BRIGHT_MIN for s, v in sc.items() if not v[1]}
        glows = sorted(((v[2], s) for s, v in sc.items() if not v[1]), reverse=True)
        chosen = glows[0][1] if glows and glows[0][0] >= GLOW_MIN and (len(glows) < 2 or glows[0][0] >= 2 * glows[1][0] + .05) else None
        e = events[-1] if events else None
        if e and e['cid'] == cid and r['t'] - e['last'] < SAME_TURN:
            e['last'] = r['t']
            for s, ok in ready.items():
                e['votes'].setdefault(s, []).append(ok)
            if chosen:
                e['chosen'].append(chosen)
            continue
        events.append({'first': r['t'], 'last': r['t'], 'slot': k, 'cid': cid, 'atb': dict(last_atb),
                       'votes': {s: [ok] for s, ok in ready.items()}, 'chosen': [chosen] if chosen else []})
    out = []
    for e in events:
        ready = sorted(s for s, v in e['votes'].items() if sum(v) * 2 >= len(v))
        chosen = max(set(e['chosen']), key=e['chosen'].count) if e['chosen'] else None
        out.append((e['first'], e['last'], e['slot'], e['cid'], ready, chosen, e['atb']))
    return out


_KB = None


def _names(cid):
    """{slot: korean name} of one monster, passives included (a passive banner is not the turn's skill)."""
    global _KB
    if _KB is None:
        _KB = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    return {str(s['slot']): (s.get('name_ko') or '', bool(s.get('passive')))
            for s in (_KB.get(str(cid)) or {}).get('skills', []) if s.get('name_ko')}


def partial_score(text, name):
    """Letter (jamo) overlap that tolerates a cut name ('불타는 영' for '불타는 영혼')."""
    import difflib
    a, b = sb.jamo(text), sb.jamo(name)
    if len(a) < 2 or not b:
        return 0.0
    m = sum(x.size for x in difflib.SequenceMatcher(None, a, b).get_matching_blocks())
    return .6 * m / len(a) + .4 * m / len(b)


def ocr_skill(reads, cid, threshold=.6, margin=.08):
    """(slot, passive) of the actor's skill whose name the OCR reads match; None when unclear.
    12-02 test on 1,443 icon-identified banners (actor known): 779 right, 34 wrong, 630 no answer."""
    names = _names(cid)
    best = None
    for x in reads:
        if not any(0xAC00 <= ord(ch) < 0xAC00 + 11172 for ch in x):
            continue
        sc = sorted(((partial_score(x, n), slot) for slot, (n, _) in names.items()), reverse=True)
        if sc and sc[0][0] >= threshold and (len(sc) < 2 or sc[0][0] - sc[1][0] >= margin):
            if best is None or sc[0][0] > best[0]:
                best = sc[0]
    return (best[1], names[best[1]][1]) if best else None


def icon_skill(img, box, cid, minimum=.45, margin=.08):
    """(slot, passive, score) of the banner's skill icon among the ACTOR's own skills only (actor known from the
    skill bar): 3-4 candidates instead of ~28, so a looser score is safe. None when unclear."""
    cat = sb._catalog()
    m = cat['monsters'].get(str(cid))
    if not m:
        return None
    x, y, w, h = box
    sx = img.size[0] / 1000.0
    crop = img.crop((max(0, int((x - 90) * sx)), max(0, int((y - 25) * sx)), int((x + 8) * sx), int((y + h + 25) * sx))).convert('RGB')
    region = np.asarray(crop.resize((max(1, int(crop.width / sx)), max(1, int(crop.height / sx))), Image.BILINEAR))
    scores = []
    for sid in m['skill_ids']:
        sk = cat['skills'].get(str(sid)) or {}
        fn = sk.get('icon_filename')
        if not fn:
            continue
        best = -1.0
        for side in sb.REPLAY_ICON_SIZES:
            t = sb._icon(fn, side)
            if t is None or t.shape[0] > region.shape[0] or t.shape[1] > region.shape[1]:
                continue
            best = max(best, float(cv2.matchTemplate(region, t, cv2.TM_CCOEFF_NORMED).max()))
        scores.append((best, str(sk.get('slot')), bool(sk.get('passive'))))
    scores.sort(reverse=True)
    if scores and scores[0][0] >= minimum and (len(scores) < 2 or scores[0][0] - scores[1][0] >= margin):
        return scores[0][1], scores[0][2], round(scores[0][0], 3)
    return None


def _hp(rec):
    return {v['cid']: (k.split(':')[0], v.get('hp') or []) for k, v in rec['slots'].items() if v.get('cid')}


def _hp_at(series, t):
    pts = [h for ts, h in series if abs(ts - t) <= .6]
    return sorted(pts)[len(pts) // 2] if pts else None


def build(rec, actions):
    """Merge skill-bar turns with banner actions (replay-actions.jsonl rows of this key)."""
    key = rec['key']
    if not (REC / key).is_dir() or not (LOGS / ('%s.jsonl' % key)).exists():
        return None
    bars = bar_events(key, rec)
    units = _hp(rec)
    side_of = {c: s for c, (s, _) in units.items()}
    acts = sorted((a for a in actions if a.get('actor')), key=lambda a: a['t'])
    active = [a for a in acts if not a.get('passive')]
    used = set()
    turns = []
    by_actor = {}
    for i, (t0, t1, slot_key, cid, ready, chosen, atb) in enumerate(bars):
        nxt = bars[i + 1][0] if i + 1 < len(bars) else t1 + 6
        # 2026-12-02 22:20: banners 2.5+ s after the bar left (6 recordings: 1 of 5 consistent with the next turn's
        # cooldowns, vs 32 of 39 within 1 s) belong to a later action of the same unit (counter / extra attack)
        ban = next((j for j, a in enumerate(active) if j not in used and a['actor'] == cid
                    and t0 - .5 <= a['t'] < min(max(nxt, t1 + .5) + .3, t1 + BANNER_LATE)), None)
        turn = {'t': t0, 'side': side_of.get(cid), 'actor': cid, 'ready': ready, 'bar_until': t1, 'chosen': chosen,
                'atb': atb}
        if ban is not None:
            used.add(ban)
            a = active[ban]
            turn.update(slot=str(a['skill']), how='bar+banner', banner_t=a['t'])
        else:
            turn.update(slot=None, how='bar')
        turns.append(turn)
        by_actor.setdefault(cid, []).append(turn)
    # banner the analyzer could not name: OCR it again against the actor's own skill names only
    rows = [json.loads(l) for l in (LOGS / ('%s.jsonl' % key)).read_text(encoding='utf8').splitlines() if l.strip()]
    banners = [r for r in rows if r.get('event') == 'banner']
    named_t = [a['t'] for a in acts]
    for i, turn in enumerate(turns):
        if turn['slot'] is not None:
            continue
        nxt = turns[i + 1]['t'] if i + 1 < len(turns) else turn['bar_until'] + 6
        for b in banners:
            if not (turn['t'] - .5 <= b['t'] < max(nxt, turn['bar_until'] + .5) + .3):
                continue
            if any(abs(b['t'] - x) < .05 for x in named_t):
                continue
            try:
                from rec_store import load_banner
                img = load_banner(key, b['file'])
            except Exception:
                continue
            ic = icon_skill(img, b['box'], turn['actor'])
            if ic and not ic[1]:
                turn.update(slot=ic[0], how='bar+icon', banner_t=b['t'])
                break
            try:
                hit = ocr_skill(sb.read(img, b['box']), turn['actor'])
            except Exception:
                hit = None
            if hit and not hit[1]:
                turn.update(slot=hit[0], how='bar+ocr', banner_t=b['t'])
                break
    # only skill 1 ready: the turn's skill is skill 1 (12-02: 191 of 1,338 skill-bar turns)
    for turn in turns:
        if turn['slot'] is None and turn['ready'] == ['1']:
            turn.update(slot='1', how='bar+forced')
    # the selected icon's white glow (seen on few turns: it flashes just before the animation; 0 wrong of 1 check)
    for turn in turns:
        if turn['slot'] is None and turn.get('chosen') and turn['chosen'] in (turn['ready'] or []):
            turn.update(slot=turn['chosen'], how='bar+glow')
    # skill from the actor's next ready set: the one skill that was ready and is now on cooldown
    pos = {id(x): i for i, x in enumerate(turns)}
    for cid, seq in by_actor.items():
        for a, b in zip(seq, seq[1:] + [None]):
            if a['slot'] is not None:
                continue
            if b is None:
                continue
            gone = [s for s in a['ready'] if s != '1' and s not in b['ready']]
            # 12-02 check on 251 banner-known turns: 'one skill went on cooldown' right 117/129 (90.7%);
            # 'nothing changed -> skill 1' right only 70/122 (own turns in between were missed) -> not used.
            if len(gone) == 1:
                # 2026-12-02 23:39 C2 (설계 34 §7.11): more turns in between than units alive means an own turn of
                # this actor was probably missed -> the cooldown change may belong to it. Known-skill check on
                # 1,117 pairs: right 85.6% when gap <= alive, 74.0% when gap > alive -> no inference there.
                gap = pos[id(b)] - pos[id(a)] - 1
                alive = sum(1 for _, series in units.values() if (_hp_at(series, a['t']) or 1) > .005)
                if gap > alive:
                    continue
                a.update(slot=gone[0], how='bar+infer')
    # banner actions with no bar (bar missed between saved frames)
    for j, a in enumerate(active):
        if j in used:
            continue
        if any(t['actor'] == a['actor'] and abs(t['t'] - a['t']) < 2.5 for t in turns):
            continue
        turns.append({'t': a['t'], 'side': side_of.get(a['actor']), 'actor': a['actor'], 'ready': None,
                      'slot': str(a['skill']), 'how': 'banner'})
    turns.sort(key=lambda x: x['t'])
    # damage / new debuffs in the window until the next turn (same rule as analyze_replay_rec.py)
    for i, t in enumerate(turns):
        t0 = t.get('banner_t', t['t'])
        t1 = min(t0 + 6, turns[i + 1]['t'] if i + 1 < len(turns) else t0 + 6)
        enemy = 'top' if t['side'] == 'bottom' else 'bottom'
        dmg = {}
        for c, (s, series) in units.items():
            if s != enemy:
                continue
            before, after = _hp_at(series, t0 - .3), _hp_at(series, t1 - .2)
            if before is not None and after is not None and before - after >= .03:
                dmg[c] = round(before - after, 3)
            elif before is not None and after is None and before < .35:
                dmg[c] = round(before, 3)
        t['damage'] = dmg
        a = next((x for x in active if x['actor'] == t['actor'] and abs(x['t'] - t0) < .05), None)
        t['new_debuffs'] = (a or {}).get('new_debuffs') or {}
    # 2026-12-03 20:5x B1 (설계 34 §7.15): 단일 대상 공격의 대상 = 맞은 적 위에 잠깐 뜬 피해 숫자·빗맞음 글자(체력 3% 미만
    # 피해·빗맞음 0·연출 중 체력바 공백에도 보임, 떼어 둔 20판 눈 확인 57/58). 실패해도 추출은 계속(라벨만 없음).
    try:
        import hit_target
        log_rows = [json.loads(l) for l in (LOGS / ('%s.jsonl' % key)).read_text(encoding='utf8').splitlines() if l.strip()]
        alive = lambda c, tt: c not in units or (_hp_at(units[c][1], tt) or 1) > .005
        for i, (cid, score) in hit_target.targets(key, rec['slots'], log_rows, REC / key, turns, alive=alive).items():
            turns[i].update(target=cid, target_how='popup', target_score=score)
    except Exception as exc:
        print('hit target failed', key, exc, flush=True)
    for a in acts:
        if a.get('passive'):
            turns.append({'t': a['t'], 'side': side_of.get(a['actor']), 'actor': a['actor'], 'slot': str(a['skill']),
                          'how': 'banner', 'passive': True, 'ready': None, 'damage': a.get('damage') or {},
                          'new_debuffs': a.get('new_debuffs') or {}})
    turns.sort(key=lambda x: x['t'])
    return turns


if __name__ == '__main__':
    keys = [a for a in sys.argv[1:] if not a.startswith('-')]
    foc = {}
    for l in (ROOT / 'data-runtime/replay-focus.jsonl').read_text(encoding='utf8').splitlines():
        if l.strip():
            r = json.loads(l); foc[r['key']] = r
    acts = {}
    for l in (ROOT / 'data-runtime/replay-actions.jsonl').read_text(encoding='utf8').splitlines():
        if l.strip():
            a = json.loads(l); acts.setdefault(a['key'], []).append(a)
    for k in keys:
        ts = build(foc[k], acts.get(k, []))
        from collections import Counter
        print(k, 'turns', sum(1 for t in ts if not t.get('passive')), Counter(t['how'] for t in ts if not t.get('passive')))
        if '-v' in sys.argv:
            for t in ts:
                print('  %6.2f %-6s %s s%s ready=%s %s dmg=%s' % (t['t'], t['side'], t['actor'], t['slot'], t['ready'],
                      t['how'] + (' passive' if t.get('passive') else ''), t['damage']))
