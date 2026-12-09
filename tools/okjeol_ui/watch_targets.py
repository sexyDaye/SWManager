"""Live check of 옥절 World Arena target choices against the kill policy (prints mismatches only)."""
import glob, json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from rta_local.policy import kill_order, is_damage_protected, kill_tier
from swmanager.skill_catalog import UnitState
EVID = os.path.join(ROOT, 'data-runtime', 'world-arena-evidence')
seen = set(); checked = bad = 0; last_report = time.time(); turn_buffs = {}
while True:
    dirs = sorted(glob.glob(os.path.join(EVID, '*')), key=os.path.getmtime)[-2:]
    for d in dirs:
        for f in sorted(glob.glob(os.path.join(d, '*.json')), key=os.path.getmtime):
            if f in seen: continue
            seen.add(f)
            try: j = json.load(open(f, encoding='utf-8'))
            except Exception: continue
            if j.get('account') != 'account2': continue
            a = j.get('action') or {}; fr = j.get('frame') or {}
            key = (d, fr.get('stage_id'))
            for e in fr.get('enemies') or []:   # protection seen on any frame of this turn counts
                turn_buffs.setdefault(key, {}).setdefault(e['id'], set()).update(e.get('buffs') or [])
            if a.get('kind') != 'target' or not str(a.get('value', '')).startswith('enemy') or not fr.get('enemies'): continue
            valid = set()
            for v in (fr.get('valid_skill_targets') or {}).values(): valid |= set(v or [])
            units = [UnitState(id=e['id'], hp=e['hp'], buffs=set(e.get('buffs') or []) | turn_buffs.get(key, {}).get(e['id'], set()), debuffs=set(e.get('debuffs') or []),
                               uid=e.get('uid')) for e in fr['enemies'] if not valid or e['id'] in valid]
            order = kill_order(units)
            if not order: continue
            chosen = next((u for u in units if u.id == a['value'] or a['value'].endswith(':' + u.id.split(':')[-1])), None)
            checked += 1
            best = order[0]
            ok = chosen is not None and (chosen is best or (kill_tier(chosen) == kill_tier(best) and is_damage_protected(chosen) == is_damage_protected(best) and chosen.hp <= best.hp + .02))
            if not ok:
                bad += 1
                desc = ' '.join(f"{u.id}:{u.hp:.2f}{'(무적)' if is_damage_protected(u) else ''}{'(방깎)' if 'defense_break' in str(u.debuffs).lower() or 'defbreak' in str(u.debuffs).lower() else ''}" for u in units)
                print(f"MISMATCH {time.strftime('%H:%M:%S')} {os.path.basename(d)[:8]} {fr.get('stage_id')} chose={a['value']} expected={best.id} skill={fr.get('selected_skill')} | {desc}", flush=True)
    if time.time() - last_report > 600 and checked:
        print(f"CHECKED {checked} target actions, mismatches {bad}", flush=True); last_report = time.time()
    time.sleep(3)
