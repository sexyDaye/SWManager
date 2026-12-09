"""Design 33 stage 3 (O2): how often would each target rule pick what top players picked? Offline, read-only.

Data: data-runtime/replay-focus.jsonl (slots, HP series, left_result) + replay-actions.jsonl (named single-target
actions) — 심판자 3 spectator replays (other players: an imitation yardstick, not 옥절 outcome learning).
For every single-target, non-AoE, non-passive action of the side that WON the replay, the alive enemies and their HP at
that moment are rebuilt; each rule ranks them; agreement = rule's first choice == the player's target.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\okjeol_target_agree.py [--json out.json]
"""
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local.threat import base_danger  # noqa: E402
from rta_local.match_review import threat_adj  # noqa: E402


def hp_at(series, t):
    v = 1.0
    for ts, hp in series:
        if ts > t:
            break
        v = hp
    return v


def load():
    recs = {}
    for l in (ROOT / 'data-runtime/replay-focus.jsonl').read_text(encoding='utf8').splitlines():
        if l.strip():
            r = json.loads(l)
            if r.get('layout_ok') and r.get('left_result') in ('win', 'lose'):
                recs[r['key']] = r
    acts = defaultdict(list)
    for l in (ROOT / 'data-runtime/replay-actions.jsonl').read_text(encoding='utf8').splitlines():
        if l.strip():
            a = json.loads(l)
            if a['key'] in recs:
                acts[a['key']].append(a)
    return recs, acts


def choices(recs, acts, winner_only=True):
    out = []
    for key, rec in recs.items():
        left = {m['cid'] for m in rec.get('left', [])}
        slots = {}
        for k, v in rec['slots'].items():
            if v.get('cid') and v.get('hp'):
                slots[v['cid']] = (k.split(':')[0], v['hp'])
        sides = {s for c, (s, _) in slots.items() if c in left}
        if len(sides) != 1:
            continue
        left_side = sides.pop()
        win_side = left_side if rec['left_result'] == 'win' else ({'top', 'bottom'} - {left_side}).pop()
        prev = {}
        for a in sorted(acts[key], key=lambda a: a['t']):
            side = a['side']
            single = len(a['damage']) == 1 and not a.get('aoe') and not a.get('passive')
            if single and (side == win_side or not winner_only):
                alive = {c: hp_at(s_hp, a['t']) for c, (s, s_hp) in slots.items() if s != side}
                alive = {c: h for c, h in alive.items() if h > 0.005}
                tgt = next(iter(a['damage']))
                if tgt in alive and len(alive) >= 2:
                    out.append({'key': key, 'alive': alive, 'target': tgt, 'prev': prev.get(side)})
            if a['damage']:
                prev[side] = max(a['damage'], key=a['damage'].get)
    return out


RULES = {
    '위협(기본+보정 threat_adj) — 현재 엔진 정적 부분': lambda c, hp, p: base_danger(c) + threat_adj(c),
    '위협(기본만, 보정 없음)': lambda c, hp, p: base_danger(c),
    '체력 30% 이하 마무리 → 위협(기본+보정) — 현재 규칙 근사': lambda c, hp, p: (hp <= 0.30) * 1000 - hp * 100 * (hp <= 0.30)
    + base_danger(c) + threat_adj(c),
    '체력 30% 이하 마무리 → 위협(기본만)': lambda c, hp, p: (hp <= 0.30) * 1000 - hp * 100 * (hp <= 0.30) + base_danger(c),
    '가장 낮은 체력': lambda c, hp, p: -hp,
    '직전 대상 계속(집중), 없으면 낮은 체력': lambda c, hp, p: (c == p) * 1000 - hp,
    '집중 → 30% 마무리 → 위협(기본만)': lambda c, hp, p: (c == p) * 2000 + (hp <= 0.30) * 1000 + base_danger(c),
}


def _units(ch):
    from types import SimpleNamespace as NS
    return [NS(id=i, uid='r:%s:%d' % (c, i), com2us_id=c, hp=h, alive=True, selectable=True, buffs=(), debuffs=(),
               status_turns=None, affinity=None) for i, (c, h) in enumerate(sorted(ch['alive'].items()))]


def engine_rank(ch, keep_focus=False):
    """Score dict from the real rta_local.policy.kill_order (no buffs/debuffs: replays do not carry them)."""
    from rta_local.policy import kill_order
    order = [u.com2us_id for u in kill_order(_units(ch))]
    if keep_focus and ch['prev'] in order[:2]:
        order.remove(ch['prev'])
        order.insert(0, ch['prev'])
    return {c: len(order) - i for i, c in enumerate(order)}


def hits(chs, rule):
    """Per-choice agreement (1/ties when the player's target is among the rule's tied first choices)."""
    out = []
    for ch in chs:
        if isinstance(rule, str):
            sc = engine_rank(ch, keep_focus=rule == 'engine+focus')
        else:
            sc = {c: rule(c, h, ch['prev']) for c, h in ch['alive'].items()}
        best = max(sc.values())
        top = [c for c, v in sc.items() if v == best]
        out.append((ch['target'] in top) / len(top))
    return out


def main():
    recs, acts = load()
    chs = choices(recs, acts)
    chance = sum(1 / len(c['alive']) for c in chs) / max(1, len(chs))
    print('리플레이 %d판, 이긴 쪽 단일 대상 선택 %d회, 무작위 기준 %.1f%%' % (len(recs), len(chs), 100 * chance))
    random.seed(7)
    rows = []
    rules = dict(RULES)
    rules['실제 엔진 kill_order (현재 보정 포함)'] = 'engine'
    rules['실제 엔진 + 직전 대상이 1·2순위면 유지'] = 'engine+focus'
    if '--no-adj' in sys.argv:
        # same engine with every learned threat_adj at 0 (what the 12-01 baseline would be without per-match tuning)
        from rta_local import match_review
        match_review.threat_adj = lambda cid: 0.0
        import rta_local.threat as T
        if hasattr(T, 'threat_adj'):
            T.threat_adj = lambda cid: 0.0
        print('(threat_adj = 0)')
    keys = sorted({c['key'] for c in chs})
    idx = defaultdict(list)
    for i, c in enumerate(chs):
        idx[c['key']].append(i)
    samples = [[i for k in random.choices(keys, k=len(keys)) for i in idx[k]] for _ in range(200)]
    for name, rule in rules.items():
        h = hits(chs, rule)
        a = sum(h) / max(1, len(h))
        bs = sorted(sum(h[i] for i in smp) / max(1, len(smp)) for smp in samples)   # bootstrap over replays
        rows.append((name, a, bs[10], bs[189]))
        print('  %-48s %.1f%%  (90%% %.1f~%.1f)' % (name, 100 * a, 100 * bs[10], 100 * bs[189]), flush=True)
    if '--json' in sys.argv:
        out = Path(sys.argv[sys.argv.index('--json') + 1])
        out.write_text(json.dumps({'choices': len(chs), 'chance': chance,
                                   'rules': [{'rule': r[0], 'agree': r[1], 'lo': r[2], 'hi': r[3]} for r in rows]},
                                  ensure_ascii=False, indent=1), encoding='utf8')


if __name__ == '__main__':
    main()
