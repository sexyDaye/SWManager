"""Build profiles/world-arena-swc.json for the SWC Special Battle (2026-11-20 ~ 12-06).

Pool: evidence/swc-20261120/pool-mapping.json (50 supported monsters from the
official notice, mapped to catalog IDs). Portraits: game-rendered pick tiles in
profiles/templates/swc/monsters/<id>.png; existing ranked/challenge portraits
are seeded there first and replaced by real SWC pick-screen tiles.
Usage: python -X utf8 tools/build_swc_profile.py [--seed]
"""
import json,shutil,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
POOL=ROOT/'evidence/swc-20261120/pool-mapping.json'
# 2026-11-20 17:12: the SWC draft uses ranked-style 74x74 tiles (stars, role, Lv40);
# support-list tiles (monsters/) do not match it. Draft tiles are the portraits.
PORTRAITS=ROOT/'profiles/templates/swc/draft'
OUT=ROOT/'profiles/world-arena-swc.json'

def seed():
    PORTRAITS.mkdir(parents=True,exist_ok=True);copied=0
    known={}
    for p in sorted(ROOT.glob('profiles/world-arena*.json')):
        if p.name=='world-arena-swc.json':continue
        try:data=json.loads(p.read_text(encoding='utf8'))
        except ValueError:continue
        for k,v in (data.get('portraits') or {}).items():known.setdefault(k,v)
    for row in json.loads(POOL.read_text(encoding='utf8'))['mapped']:
        src=known.get(row['id']);dst=PORTRAITS/(row['id']+'.png')
        if src and not dst.exists() and (ROOT/src).exists():shutil.copyfile(ROOT/src,dst);copied+=1
    return copied

def build():
    base=json.loads((ROOT/'profiles/world-arena-challenge.json').read_text(encoding='utf8'))
    catalog=json.loads((ROOT/base['catalog']).read_text(encoding='utf8'))['monsters']
    ids=[]
    for row in json.loads(POOL.read_text(encoding='utf8'))['mapped']:
        if row['id'] not in ids:ids.append(row['id'])
    # Monsters identified only from SWC pick tiles (e.g. unmapped names) join too.
    for p in sorted(PORTRAITS.glob('*.png')):
        if p.stem not in ids and p.stem in catalog:ids.append(p.stem)
    missing=[i for i in ids if i not in catalog]
    if missing:raise SystemExit('not in catalog: '+', '.join(missing))
    profile=dict(base);profile['mode']='swc';profile['favorites']=ids
    profile['portraits']={i:f'profiles/templates/swc/draft/{i}.png' for i in ids if (PORTRAITS/(i+'.png')).exists()}
    OUT.write_text(json.dumps(profile,ensure_ascii=False,indent=2),encoding='utf8')
    return len(ids),len(profile['portraits'])

if __name__=='__main__':
    if '--seed' in sys.argv:print('seeded',seed())
    print('favorites/portraits',*build())
