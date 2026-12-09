"""Apply a balance patch (data-reference/balance-patch-*.json) to the engine's skill data (design 30).

Targets (same skill, three files):
  data-reference/skill-kb.json      engine knowledge base: text_ko, cooldown, hits, multiplier, roles
  data-reference/skill-kb-ko.json   collected Korean skill text (input of build_skill_kb.py)
  data-reference/swarfarm/catalog.json  draft/planner skills: base_cooldown, effects, roles, leader skill

Idempotent: every applied entry is recorded per skill (`balance_patches`), so running twice changes nothing and the
patch can be re-applied after build_skill_kb.py regenerates skill-kb.json.
Usage: python tools/apply_balance_patch.py [patch.json] [--check]
"""
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data-reference'
CD = re.compile(r'\(쿨타임 (\d+)턴\)')
MARKERS = ('[사용하지 않아도', '(쿨타임')


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def save(path, data, stamp):
    """Keep each file's own layout: skill-kb*.json indent 0 (CRLF), catalog.json compact; same escaping."""
    backup = path.with_name(path.name + '.bak-' + stamp)
    raw = path.read_text(encoding='utf8')
    if not backup.exists():
        shutil.copy2(path, backup)
    ascii_only = raw.isascii()   # escaped files stay escaped; files with raw Hangul stay raw
    if raw.startswith('{' + chr(10)):          # read_text turns CRLF into LF
        text = json.dumps(data, ensure_ascii=ascii_only, indent=0)
    else:
        text = json.dumps(data, ensure_ascii=ascii_only, separators=(',', ':'))
    path.write_text(text, encoding='utf8')


def text_edit(text, entry):
    """Return (new_text, problems). Already-applied pieces are left alone."""
    problems = []
    for old, new in entry.get('replace', []):
        if old in text:
            text = text.replace(old, new, 1)
        elif new not in text:
            problems.append('replace target missing: ' + old)
    extra = entry.get('append')
    if extra and extra not in text:
        cut = min([text.find(m) for m in MARKERS if m in text] or [len(text)])
        text = (text[:cut].rstrip() + ' ' + extra + ' ' + text[cut:]).strip()
    delta = entry.get('cooldown_delta')
    if delta:
        text = CD.sub(lambda m: '(쿨타임 %d턴)' % max(1, int(m.group(1)) + delta), text, count=1)
    return text, problems


def by_slot(skills, slot):
    return next((s for s in skills if s.get('slot') == slot), None)


def apply(patch, kb, ko, catalog):
    report = []
    stamp = patch['patch']
    effect_proto = {}
    for sk in catalog['skills'].values():
        for e in sk.get('effects', []):
            effect_proto.setdefault(e['name'], e)
    done_catalog = set()
    for entry in patch['skills']:
        for cid in entry['cids']:
            row = {'key': entry['key'], 'cid': cid, 'changed': [], 'problems': []}
            report.append(row)
            mon = kb['monsters'].get(cid)
            skill = by_slot(mon['skills'], entry['slot']) if mon else None
            if skill is None:
                row['problems'].append('kb skill missing')
                continue
            applied = skill.setdefault('balance_patches', [])
            tag = stamp + ':' + entry['key']
            if tag in applied:
                row['changed'].append('already applied')
                continue
            text, problems = text_edit(skill.get('text_ko') or '', entry)
            row['problems'] += problems
            if text != skill.get('text_ko'):
                skill['text_ko'] = text
                row['changed'].append('kb text')
            delta = entry.get('cooldown_delta')
            if delta:
                for field in ('cooldown', 'base_cooldown'):
                    if isinstance(skill.get(field), int):
                        skill[field] = max(1, skill[field] + delta)
                row['changed'].append('kb cooldown %+d' % delta)
            if entry.get('hits') is not None:
                skill['hits'] = entry['hits']
                row['changed'].append('kb hits=%d' % entry['hits'])
            scale = entry.get('multiplier_scale')
            if scale:
                for field in ('multiplier', 'base_multiplier'):
                    if isinstance(skill.get(field), (int, float)):
                        skill[field] = round(skill[field] * scale, 3)
                row['changed'].append('kb multiplier x%.2f' % scale)
            for role in entry.get('roles_add', []):
                if role not in skill.setdefault('roles', []):
                    skill['roles'].append(role)
            skill['patch_note_ko'] = entry['summary_ko']
            applied.append(tag)
            # collected Korean text (build_skill_kb input)
            kmon = ko['monsters'].get(cid)
            kskill = by_slot(kmon['skills'], entry['slot']) if kmon else None
            if kskill is not None:
                ktext, _ = text_edit(kskill.get('text_ko') or '', entry)
                if ktext != kskill.get('text_ko'):
                    kskill['text_ko'] = ktext
                    row['changed'].append('ko text')
                if delta:
                    for field in ('cooldown', 'max_cooldown'):
                        if isinstance(kskill.get(field), int):
                            kskill[field] = max(1, kskill[field] + delta)
            # catalog (shared skill ids are patched once)
            cmon = catalog['monsters'].get(cid)
            if cmon:
                cskill = next((catalog['skills'][str(i)] for i in cmon['skill_ids']
                               if catalog['skills'][str(i)].get('slot') == entry['slot']), None)
                if cskill is not None and cskill['id'] not in done_catalog:
                    done_catalog.add(cskill['id'])
                    if delta and isinstance(cskill.get('base_cooldown'), int):
                        cskill['base_cooldown'] = max(1, cskill['base_cooldown'] + delta)
                        row['changed'].append('catalog cooldown %+d' % delta)
                    drop = set(entry.get('effects_remove', []))
                    if drop:
                        before = len(cskill.get('effects', []))
                        cskill['effects'] = [e for e in cskill.get('effects', []) if e['name'] not in drop]
                        if len(cskill['effects']) != before:
                            row['changed'].append('catalog -' + ','.join(sorted(drop)))
                    for add in entry.get('effects_add', []):
                        if any(e['name'] == add['name'] and e.get('note') == add.get('note') for e in cskill.get('effects', [])):
                            continue
                        proto = effect_proto.get(add['name'], {})
                        effect = {'id': proto.get('id'), 'name': add['name'], 'role': add.get('role', proto.get('role', 'other')),
                                  'self': add.get('self', False), 'aoe': add.get('aoe', False),
                                  'single': not add.get('aoe', False) and not add.get('self', False),
                                  'chance': add.get('chance', 0), 'conditional': add.get('conditional', False),
                                  'note': add.get('note', ''), 'patch': stamp}
                        cskill.setdefault('effects', []).append(effect)
                        row['changed'].append('catalog +' + add['name'])
                    for role in entry.get('roles_add', []):
                        if role not in cskill.setdefault('roles', []):
                            cskill['roles'].append(role)
    for entry in patch.get('awakening', []):
        for cid in entry['cids']:
            mon = kb['monsters'].get(cid)
            if mon is not None and mon.get('awaken_ko') != entry['awaken_ko']:
                mon['awaken_ko'] = entry['awaken_ko']
                report.append({'key': 'awaken', 'cid': cid, 'changed': ['awaken_ko'], 'problems': []})
    for entry in patch.get('leader', []):
        for cid in entry['cids']:
            changed = []
            for source in (kb, ko):
                mon = source['monsters'].get(cid)
                if mon is not None and mon.get('leader_ko') != entry['leader_ko']:
                    mon['leader_ko'] = entry['leader_ko']
                    changed.append('leader_ko')
            cmon = catalog['monsters'].get(cid)
            if cmon and cmon.get('leader_skill'):
                for k, v in entry['catalog'].items():
                    if cmon['leader_skill'].get(k) != v:
                        cmon['leader_skill'][k] = v
                        changed.append('catalog leader ' + k)
            report.append({'key': 'leader', 'cid': cid, 'changed': changed, 'problems': []})
    return report


def main(argv):
    check = '--check' in argv
    args = [a for a in argv if not a.startswith('--')]
    patch_path = Path(args[0]) if args else DATA / 'balance-patch-20261127.json'
    patch = load(patch_path)
    paths = {'kb': DATA / 'skill-kb.json', 'ko': DATA / 'skill-kb-ko.json', 'catalog': DATA / 'swarfarm/catalog.json'}
    data = {k: load(p) for k, p in paths.items()}
    report = apply(patch, data['kb'], data['ko'], data['catalog'])
    problems = [r for r in report if r['problems']]
    for r in report:
        print(r['key'], r['cid'], ', '.join(r['changed']) or '-', ('PROBLEM ' + '; '.join(r['problems'])) if r['problems'] else '')
    print('entries', len(report), 'problems', len(problems))
    if problems or check:
        return 1 if problems else 0
    stamp = patch['patch'].replace('-', '') + '-patch'
    for key, path in paths.items():
        save(path, data[key], stamp)
    update_manifest(paths['catalog'], patch['patch'], stamp)
    print('written')
    return 0


def update_manifest(catalog_path, patch_id, stamp):
    """SkillPlanner.load refuses a catalog whose sha256 differs from catalog.manifest.json
    ('compiled_catalog_integrity_failure'). The patched catalog is the new approved artifact: record its hash and
    the patches applied. build_skill_catalog.py rewrites both from the snapshot -> re-run this tool afterwards."""
    import hashlib
    mp = catalog_path.with_name('catalog.manifest.json')
    if not mp.exists():
        return
    manifest = json.loads(mp.read_text(encoding='utf8'))
    backup = mp.with_name(mp.name + '.bak-' + stamp)
    if not backup.exists():
        shutil.copy2(mp, backup)
    manifest.setdefault('compiled_sha256', manifest['catalog_sha256'])
    manifest['catalog_sha256'] = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    patches = manifest.setdefault('balance_patches', [])
    if patch_id not in patches:
        patches.append(patch_id)
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
