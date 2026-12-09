"""Design 34 §7 step 2 — one ML record per replay, then delete the verified recording.

Inputs (per key): data-runtime/replay-focus.jsonl (popup teams, result, unit slots with x and HP series),
data-runtime/replay-actions.jsonl (named actions), data-runtime/replay-rec/<key>.jsonl (per-frame bars + status icons).
Draft-only replays: data-runtime/replay-drafts.jsonl.
Output: data-runtime/ml/replays/<key>.json
  draft: {first: [5 picks with order], second: [...], order: [(pick_no, side, cid)], bans, leaders, first_won}
  turns: [{t, side('first'|'second'), actor, slot, aoe, passive, damage{cid}, debuffs_applied{cid:[..]},
           state: {cid: {hp, side, buffs[], debuffs[]}}}]   (battle replays only)
The popup keeps the first picker on the LEFT (design 34 §7.1): left [0]=pick 1, [1][3]=4-5, [2][4]=8-9;
right [1][3]=2-3, [2][4]=6-7, [0]=10.
--delete   after a record is written and verified (>= MIN_TURNS turns, 4+4 units placed), remove
           qa-native/replay-rec/<key>/ (frames and banner images) and log it in data-runtime/ml/deleted.jsonl.
Usage: .venv\\Scripts\\python.exe -X utf8 tools\\ml\\extract.py [--delete]
"""
import json
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
RT = ROOT / 'data-runtime'
OUT = RT / 'ml' / 'replays'
DELETED = RT / 'ml' / 'deleted.jsonl'
VIDEO = ROOT / 'qa-native' / 'replay-rec'
MIN_TURNS = 5
LEFT_PICK_NO = {0: 1, 1: 4, 3: 5, 2: 8, 4: 9}
RIGHT_PICK_NO = {1: 2, 3: 3, 2: 6, 4: 7, 0: 10}


def jl(p):
    p = Path(p)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding='utf8').splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def draft_of(left, right, left_result):
    if len(left) != 5 or len(right) != 5 or left_result not in ('win', 'lose'):
        return None
    order = []
    for i, m in enumerate(left):
        order.append((LEFT_PICK_NO[i], 'first', m.get('cid')))
    for i, m in enumerate(right):
        order.append((RIGHT_PICK_NO[i], 'second', m.get('cid')))
    order.sort()
    pick = lambda side, team, nos: [{'pick_no': nos[i], 'cid': m.get('cid'), 'banned': bool(m.get('banned')),
                                     'leader': bool(m.get('leader'))} for i, m in enumerate(team)]
    return {'first': sorted(pick('first', left, LEFT_PICK_NO), key=lambda x: x['pick_no']),
            'second': sorted(pick('second', right, RIGHT_PICK_NO), key=lambda x: x['pick_no']),
            'order': order, 'first_won': left_result == 'win'}


def state_track(rec_log, slots):
    """[(t, {cid: {'buffs', 'debuffs'}})] from the per-frame status icons, bars matched to slots by x."""
    xs = [(v['x'], k.split(':')[0], v.get('cid')) for k, v in slots.items() if v.get('cid')]
    out = []
    for fr in rec_log:
        st = fr.get('status')
        if not st:
            continue
        snap = {}
        for s in st:
            row, x = s['bar'][0], s['bar'][1]
            near = [(abs(x - sx), cid) for sx, srow, cid in xs if srow == row and abs(x - sx) <= 40]
            if near:
                cid = min(near)[1]
                snap[cid] = {'buffs': s.get('buffs') or [], 'debuffs': s.get('debuffs') or []}
        if snap:
            out.append((fr['t'], snap))
    return out


def hp_at(series, t):
    v = 1.0
    for ts, h in series:
        if ts > t:
            break
        v = h
    return v


_KB = None


def skill_flags(cid, slot):
    """(aoe, passive) from data-reference/skill-kb.json."""
    global _KB
    if _KB is None:
        _KB = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    for s in (_KB.get(str(cid)) or {}).get('skills', []):
        if str(s.get('slot')) == str(slot):
            return bool(s.get('aoe')), bool(s.get('passive'))
    return False, False


def reread_map(rec):
    """{예전 cid: 지금 cid} — 속성 다시 읽기(tools/ml/replay_reread.py)로 고친 칸. 행동 기록(replay-actions.jsonl)과 영상 분석은
    녹화 때의 예전 cid를 씀(12-03 18:5x 설계 34 §7.13: 고친 뒤 만든 전투 기록 63개가 팀은 새 cid, 행동은 예전 cid였음)."""
    return {str(p['reread_from']): str(p['cid']) for s in ('left', 'right') for p in rec.get(s) or []
            if p.get('reread_from') and p.get('cid') and str(p['reread_from']) != str(p['cid'])}


def remap_cids(obj, units, cmap):
    """obj(행동 목록·턴 목록) 안의 예전 cid → 지금 cid. 지금 전투에 없는 cid(밴 칸)는 그대로, 예전 cid가 지금 전투에도
    있으면(같은 몬스터 두 마리 — 구분 불가) None."""
    pairs = {a: b for a, b in cmap.items() if b in units}
    if not pairs:
        return obj
    if any(a in units for a in pairs):
        return None
    s = json.dumps(obj, ensure_ascii=False)
    for a, b in pairs.items():
        s = s.replace('"%s"' % a, '"%s"' % b)
    return json.loads(s)


def build_battle(rec, acts):
    d = draft_of(rec.get('left') or [], rec.get('right') or [], rec.get('left_result'))
    slots = rec.get('slots') or {}
    if not d or not rec.get('layout_ok'):
        return None
    side_of_row = {'bottom': 'first', 'top': 'second'}      # bottom row = popup LEFT player (replay_watch layout note)
    units = {v['cid']: (side_of_row[k.split(':')[0]], v['hp']) for k, v in slots.items() if v.get('cid')}
    cmap = reread_map(rec)
    if cmap:
        acts = remap_cids(acts, set(units), cmap)
        if acts is None:
            print('reread cid clash, not built', rec['key'], cmap, flush=True)
            return None
    track = state_track(jl(RT / 'replay-rec' / ('%s.jsonl' % rec['key'])), slots)
    turns = []
    ti = 0
    status = {}
    # 2026-12-02 design 34 §7.4-6: skill-bar turns (actor + exact ready skills every turn) when frames exist
    v2 = None
    try:
        from turns import build as build_v2
        v2 = build_v2(rec, acts)
    except Exception as exc:          # a damaged recording keeps the banner-only reading
        print('turns v2 failed', rec['key'], exc)
    src = v2 if v2 is not None else [dict(a, slot=str(a['skill'])) for a in sorted(acts, key=lambda a: a['t'])]
    for a in src:
        if a.get('actor') is None:
            continue
        while ti < len(track) and track[ti][0] <= a['t']:
            status.update(track[ti][1])
            ti += 1
        atb = a.get('atb') or {}
        state = {c: {'side': s, 'hp': round(hp_at(h, a['t']), 3), 'buffs': (status.get(c) or {}).get('buffs', []),
                     'debuffs': (status.get(c) or {}).get('debuffs', []), 'atb': atb.get(c)} for c, (s, h) in units.items()}
        slot = a.get('slot')
        aoe, passive = skill_flags(a['actor'], slot) if slot is not None else (False, bool(a.get('passive')))
        turns.append({'t': a['t'], 'side': side_of_row.get(a['side'], a['side']), 'actor': str(a['actor']),
                      'slot': None if slot is None else str(slot), 'aoe': bool(aoe),
                      'passive': bool(a.get('passive') or passive),
                      'ready': a.get('ready'), 'how': a.get('how'), 'damage': a.get('damage') or {},
                      'debuffs_applied': a.get('new_debuffs') or {}, 'state': state})
        if a.get('target'):          # 2026-12-03 B1 (설계 34 §7.15): 피격 표시로 찾은 대상(turns.build)
            turns[-1].update(target=str(a['target']), target_how=a.get('target_how'), target_score=a.get('target_score'))
    if cmap:
        turns = remap_cids(turns, set(units), cmap)          # 영상 분석(스킬 바)에서 온 cid도
        if turns is None:
            return None
    return {'key': rec['key'], 'at': rec.get('at'), 'by': rec.get('by'), 'tier': rec.get('tier'), 'kind': 'battle', 'draft': d, 'turns': turns,
            'turns_v': 2 if v2 is not None else 1,
            'n_active': sum(1 for x in turns if not x['passive'])}


def _build_one(item):
    rec, a = item
    try:
        return build_battle(rec, a)
    except Exception as exc:
        print('build failed', rec.get('key'), exc, flush=True)
        return None


def main():
    delete = '--delete' in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    acts = defaultdict(list)
    for a in jl(RT / 'replay-actions.jsonl'):
        acts[a['key']].append(a)
    n_b = n_d = n_del = 0
    deleted = {r['key'] for r in jl(DELETED)}
    # 2026-12-03 15:5x (설계 34 §7.13 A3/A6): 속성 판독을 확인할 수 없는 판(tools/ml/replay_reread.py 장부의 ambiguous /
    # unverifiable / 치환 불가)은 학습 기록을 만들지 않음 — 파생 기록은 data-runtime/ml/replays-excluded/로 옮겨져 있음
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from replay_reread import excluded_keys
        skip = excluded_keys()
    except Exception as exc:
        print('reread ledger unreadable', exc, flush=True)
        skip = set()
    focus = [r for r in jl(RT / 'replay-focus.jsonl') if r.get('key') not in skip]
    # 2026-12-02: the skill-bar frame scan (~20 s per replay) runs in a process pool first
    todo = []
    for rec in focus:
        out = OUT / ('%s.json' % rec['key'])
        if not (VIDEO / rec['key']).is_dir() or not rec.get('layout_ok'):
            continue
        try:
            old = json.loads(out.read_text(encoding='utf8')) if out.exists() else {}
        except ValueError:
            old = {}
        if old.get('turns_v') == 2 and old.get('n_banner_acts') == len(acts.get(rec['key'], ())):
            continue
        todo.append((rec, acts.get(rec['key'], [])))
    built = {}
    if todo:
        from multiprocessing import Pool
        with Pool(int(next((a.split('=')[1] for a in sys.argv if a.startswith('--jobs=')), 4))) as pool:
            for r in pool.imap_unordered(_build_one, todo):
                if r:
                    built[r['key']] = r
    for rec in focus:
        out = OUT / ('%s.json' % rec['key'])
        video0 = VIDEO / rec['key']
        if out.exists():
            try:
                old = json.loads(out.read_text(encoding='utf8'))
            except ValueError:
                old = {}
            # skill-bar record of a deleted recording (frames gone), or already built from the same banner actions
            # (the frame scan takes ~20 s per replay)
            if old.get('turns_v') == 2 and (not video0.is_dir() or old.get('n_banner_acts') == len(acts.get(rec['key'], ()))):
                n_b += 1
                r = old
                if delete and video0.is_dir() and r['n_active'] >= MIN_TURNS and r['key'] not in deleted:
                    pass          # falls through to the delete step below
                else:
                    continue
            else:
                r = None
        else:
            r = None
        if r is None:
            r = built.get(rec['key']) or build_battle(rec, acts.get(rec['key'], ()))
            if not r:
                continue
            r['n_banner_acts'] = len(acts.get(rec['key'], ()))
            (OUT / ('%s.json' % r['key'])).write_text(json.dumps(r, ensure_ascii=False), encoding='utf8')
            n_b += 1
        # 2026-12-03 16:1x (설계 34 §7.13 B): 녹화를 지우기 전에 픽 화면 채워지는 순서로 '왼쪽 = 선픽' 확인(tools/ml/pick_order.py)
        if video0.is_dir() and 'pick_check' not in r:
            try:
                from pick_order import check as pick_check
                r['pick_check'] = pick_check(video0)
                (OUT / ('%s.json' % r['key'])).write_text(json.dumps(r, ensure_ascii=False), encoding='utf8')
            except Exception as exc:
                print('pick check failed', r['key'], exc, flush=True)
        video, packed = VIDEO / r['key'], VIDEO / (r['key'] + '.zip')
        if delete and (video.is_dir() or packed.exists()) and r['n_active'] >= MIN_TURNS and r['key'] not in deleted                 and r['key'] in acts:
            size = (sum(f.stat().st_size for f in video.rglob('*') if f.is_file()) if video.is_dir() else 0) +                 (packed.stat().st_size if packed.exists() else 0)
            if video.is_dir():
                shutil.rmtree(video)
            if packed.exists():
                packed.unlink()
            with open(DELETED, 'a', encoding='utf8') as fh:
                fh.write(json.dumps({'key': r['key'], 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'bytes': size,
                                     'turns': len(r['turns']), 'active': r['n_active']}) + '\n')
            n_del += 1
    for rec in jl(RT / 'replay-drafts.jsonl'):
        if rec.get('key') in skip:
            continue
        d = draft_of(rec.get('left') or [], rec.get('right') or [], rec.get('left_result'))
        if not d or (OUT / ('%s.json' % rec['key'])).exists():
            continue
        (OUT / ('%s.json' % rec['key'])).write_text(json.dumps(
            {'key': rec['key'], 'at': rec.get('at'), 'by': rec.get('by'), 'kind': 'draft', 'draft': d, 'turns': []},
            ensure_ascii=False), encoding='utf8')
        n_d += 1
    print('battle records', n_b, '| draft-only records', n_d, '| recordings deleted', n_del)


if __name__ == '__main__':
    main()
