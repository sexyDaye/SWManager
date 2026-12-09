"""Turn-by-turn reading of recorded replays (tools/claude/replay_watch.py, 2026-11-29 19:00).

For every skill banner in data-runtime/replay-rec/<key>.jsonl: who acted (skill icon match on the full-resolution
banner frame, OCR fallback), then within the action window (until the next banner, max 6 s) which enemy lost HP and
which enemy gained a new harmful effect (stun/freeze/sleep/... from the status icons). Output:
  data-runtime/replay-actions.jsonl  one line per action {key, t, side, actor, skill, damage{cid: hp lost}, new_debuffs{cid: [..]}}
  stdout: per replay (-v) the action list; totals: hard-CC distribution (spread vs same target, CC on the side's
          highest-threat enemy), first target per side, our engine's top danger vs top players' first focus.

Usage: .venv/Scripts/python.exe -X utf8 tools/claude/analyze_replay_rec.py [-v] [key ...]
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local.skill_banner import icon_match, read, best_match, REPLAY_ICON_SIZES  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rec_store import load_banner  # noqa: E402
from rta_local.threat import base_danger, knowledge  # noqa: E402
from rta_local.match_review import threat_adj  # noqa: E402

V = '-v' in sys.argv
# 2026-11-30 16:20: --out=<path> and --part=i/n split the rebuild over processes (merged afterwards)
OPT = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
KEYS = [a for a in sys.argv[1:] if not a.startswith('-')]
PART = tuple(int(x) for x in OPT['part'].split('/')) if 'part' in OPT else None
HARD = {'stun', 'freeze', 'sleep', 'provoke', 'silence', 'oblivion', 'confusion'}
kb, _, _ = knowledge()
names_kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']


def nm(c):
    m = names_kb.get(str(c)) or {}
    return m.get('name_ko') or m.get('name') or str(c)


def danger(c):
    return base_danger(c) + threat_adj(c)


def slot_of(slots, side, x):
    best = min(((abs(v['x'] - x), k) for k, v in slots.items() if k.startswith(side) and v.get('cid')), default=None)
    return best[1] if best and best[0] <= 25 else None


recs = [json.loads(l) for l in (ROOT / 'data-runtime/replay-focus.jsonl').read_text(encoding='utf8').splitlines() if l.strip()]
# 2026-11-30 16:40: the 14:43 automatic run was killed midway and left a half-rebuilt replay-actions.jsonl;
# write a temporary file and replace the real one only when the run completes.
OUT_PATH = Path(OPT.get('out') or (ROOT / 'data-runtime/replay-actions.jsonl'))
OUT_TMP = OUT_PATH.with_name(OUT_PATH.name + '.tmp')
out = open(OUT_TMP, 'w', encoding='utf8')
# 2026-12-02 design 34 §7: recordings are deleted after the ML record is extracted (tools/ml/extract.py --delete).
# A deleted recording cannot be re-read, so its already-analysed actions are carried over unchanged.
_KEPT = {}
_CANON = ROOT / 'data-runtime/replay-actions.jsonl'      # the canonical file, also when --out points elsewhere
if _CANON.exists():
    for _l in _CANON.read_text(encoding='utf8').splitlines():
        try:
            _KEPT.setdefault(json.loads(_l)['key'], []).append(_l)
        except (ValueError, KeyError):
            pass


def skill_flags(cid, slot):
    """(aoe, passive) from skill-kb: an AoE that visibly hit one enemy or a passive banner is not a target choice."""
    for s in (names_kb.get(str(cid)) or {}).get('skills', []):
        if str(s.get('slot')) == str(slot):
            return bool(s.get('aoe')), bool(s.get('passive'))
    return None, None


cc_uses = []            # (attacker side team, target cid, rank of target danger within its alive team, same_as_previous)
first_target, engine_agree = Counter(), [0, 0]
for rec in recs:
    if KEYS and rec['key'] not in KEYS:
        continue
    if PART and int(rec['key'][:8], 16) % PART[1] != PART[0]:
        continue
    logp = ROOT / 'data-runtime/replay-rec' / ('%s.jsonl' % rec['key'])
    if (not (ROOT / 'qa-native/replay-rec' / rec['key']).is_dir() and not (ROOT / 'qa-native/replay-rec' / (rec['key'] + '.zip')).exists()
            and rec['key'] in _KEPT):
        for _l in _KEPT[rec['key']]:
            out.write(_l + chr(10))
        continue
    if not logp.exists() or not rec.get('layout_ok'):
        continue
    slots = rec['slots']
    side_of = {v['cid']: k.split(':')[0] for k, v in slots.items() if v.get('cid')}
    cids = sorted(side_of)
    names = {}
    for cid in cids:
        for s in (kb.get(cid) or {}).get('skills', []):
            if s.get('name_ko') and not s.get('passive'):
                names['%s:%s' % (cid, s['slot'])] = s['name_ko']
    rows = []
    for l in logp.read_text(encoding='utf8').splitlines():
        try:
            rows.append(json.loads(l))
        except ValueError:
            pass  # a line cut by a stopped recorder
    frames = [r for r in rows if 'bars' in r]
    # 2026-12-02: the recorder tracks several banners at once and writes each when it ends -> sort by start time
    banners = sorted((r for r in rows if r.get('event') == 'banner'), key=lambda r: r['t'])
    # HP per slot over time and status per slot over time
    hp = defaultdict(list); status = defaultdict(list)
    for r in frames:
        for side, x, y, w in r['bars']:
            k = slot_of(slots, side, x)
            if k:
                hp[k].append((r['t'], min(1, w / slots[k]['full'])))
        for s in r.get('status', []):
            k = slot_of(slots, s['bar'][0], s['bar'][1])
            if k:
                status[k].append((r['t'], set(s['debuffs'])))

    def hp_at(k, t):
        pts = [v for tt, v in hp[k] if abs(tt - t) <= .6]
        return sorted(pts)[len(pts) // 2] if pts else None

    def debuffs_between(k, a, b):
        return set().union(*[d for tt, d in status[k] if a <= tt <= b] or [set()])

    actions = []
    for i, b in enumerate(banners):
        img = load_banner(rec['key'], b['file'])        # crop or full frame, folder or zip (rec_store)
        hit = icon_match(img, b['box'], cids, REPLAY_ICON_SIZES)
        how = 'icon'
        if not hit:
            hit = best_match(read(img, b['box']), names); how = 'ocr'
        if not hit:
            actions.append({'t': b['t'], 'actor': None}); continue
        actor, skill = hit[0].split(':')
        prev_a = next((a for a in reversed(actions) if a.get('actor')), None)
        if prev_a and prev_a['actor'] == actor and prev_a['skill'] == skill and b['t'] - prev_a['t'] < 1.5:
            continue  # the same banner read again while it fades
        side = side_of.get(actor)
        enemy_side = 'top' if side == 'bottom' else 'bottom'
        t0 = b['t']; t1 = min(t0 + 6, banners[i + 1]['t'] if i + 1 < len(banners) else t0 + 6)
        dmg, new = {}, {}
        for k, v in slots.items():
            if not v.get('cid') or not k.startswith(enemy_side):
                continue
            before, after = hp_at(k, t0 - .3), hp_at(k, t1 - .2)
            if before is not None and after is not None and before - after >= .03:
                dmg[v['cid']] = round(before - after, 3)
            elif before is not None and after is None and before < .35:
                dmg[v['cid']] = round(before, 3)  # died
            added = debuffs_between(k, t0 + .5, t1) - debuffs_between(k, t0 - 1.5, t0)
            if added:
                new[v['cid']] = sorted(added)
        aoe, passive = skill_flags(actor, skill)
        a = {'key': rec['key'], 't': t0, 'side': side, 'actor': actor, 'skill': skill, 'how': how,
             'aoe': aoe, 'passive': passive, 'damage': dmg, 'new_debuffs': new}
        actions.append(a)
        out.write(json.dumps(a, ensure_ascii=False) + '\n')
    # summaries
    for side in ('bottom', 'top'):
        acts = [a for a in actions if a.get('side') == side and a['damage']]
        if acts:
            tgt = max(acts[0]['damage'], key=acts[0]['damage'].get)
            first_target[tgt] += 1
            enemies = [v['cid'] for k, v in slots.items() if v.get('cid') and not k.startswith(side)]
            engine_agree[1] += 1; engine_agree[0] += tgt == max(enemies, key=danger)
    prev = {}
    for a in actions:
        for c, effs in a.get('new_debuffs', {}).items():
            if set(effs) & HARD:
                enemies = sorted((v['cid'] for k, v in slots.items() if v.get('cid') and not k.startswith(a['side'])),
                                 key=lambda e: -danger(e))
                cc_uses.append((c, enemies.index(c) + 1 if c in enemies else None, prev.get(a['side']) == c))
                prev[a['side']] = c
    if V:
        print('==', rec['key'], 'left', rec.get('left_result'), 'banners', len(banners),
              'named', sum(1 for a in actions if a.get('actor')))
        for a in actions:
            if not a.get('actor'):
                print('  %5.1fs ?' % a['t']); continue
            print('  %5.1fs %-6s %s %s스킬 -> 피해 %s  새 해로운효과 %s' % (
                a['t'], a['side'], nm(a['actor']), a['skill'],
                ', '.join('%s %d%%' % (nm(c), round(100 * v)) for c, v in a['damage'].items()) or '-',
                ', '.join('%s %s' % (nm(c), '/'.join(v)) for c, v in a['new_debuffs'].items()) or '-'))
out.close()
import os  # noqa: E402
os.replace(OUT_TMP, OUT_PATH)
print('first target (top players):', ', '.join('%s %d' % (nm(c), n) for c, n in first_target.most_common(15)))
print('engine top danger == first target: %d/%d' % tuple(engine_agree))
if cc_uses:
    ranks = Counter(r for _, r, _ in cc_uses)
    print('hard CC uses %d: on enemy danger rank %s; same target as the side\'s previous CC %d' % (
        len(cc_uses), dict(sorted(ranks.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))), sum(s for _, _, s in cc_uses)))
    print('hard CC targets:', ', '.join('%s %d' % (nm(c), n) for c, n in Counter(c for c, _, _ in cc_uses).most_common(15)))
