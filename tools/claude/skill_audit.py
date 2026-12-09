"""2026-12-05 skill usage audit (docs/okjeol/skill-audit-20261205.md).
A: static table of roster+form active skills. B/D: evidence-frame counts per (actor, skill)."""
import json,glob,os,sys,collections
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from swmanager.skill_catalog import SkillPlanner
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pl=SkillPlanner.load(os.path.join(ROOT,'data-reference/swarfarm/catalog.json'))
ko=json.load(open(os.path.join(ROOT,'data-reference/skill-kb-ko.json'),encoding='utf8'))['monsters']
by={m.get('id'):str(k) for k,m in pl.monsters.items()}
roster={};forms={}
for acc,f in (('account1','rta-local-account1.json'),('account2','rta-local-account2.json'),('account3','world-arena-account3.json')):
    p=json.load(open(os.path.join(ROOT,'profiles',f),encoding='utf8'))
    for i in p['favorites']:
        i=str(i);roster.setdefault(i,set()).add(acc)
        t=(pl.monsters.get(i) or {}).get('transforms_to')
        if t in by:forms[by[t]]=i;roster.setdefault(by[t],set()).update(roster[i])
icons=os.path.join(ROOT,'data-reference/swarfarm/icons/skills')
name=lambda m:(ko.get(m) or {}).get('name_ko') or (pl.monsters.get(m) or {}).get('name')
static=[]
for m in sorted(roster):
    for sid in (pl.monsters.get(m) or {}).get('active_skill_ids',()):
        s=pl.skills[str(sid)]
        static.append({'monster':m,'name':name(m),'form_of':forms.get(m),'accounts':sorted(roster[m]),'slot':s['slot'],'skill':sid,
                       'target':s['target'],'review':s['review'],'block':pl.static_block(m,sid),
                       'icon':os.path.exists(os.path.join(icons,s.get('icon_filename') or '-'))})
# B: evidence
cnt=collections.defaultdict(collections.Counter);turns=collections.Counter()
for j in glob.glob(os.path.join(ROOT,'data-runtime/world-arena-evidence/*/*.json')):
    try:d=json.load(open(j,encoding='utf8'))
    except Exception:continue
    f=d.get('frame') or {}
    if f.get('stage')!='turn' or not f.get('actor_id'):continue
    a=str(f['actor_id']);acc=d.get('account') or f.get('account')
    key=(f.get('match_id'),f.get('stage_id'))
    turns[a]+=1
    rs={str(k):v for k,v in (f.get('ready_skills') or {}).items()}
    sel=(d.get('selection') or {})
    for sid in (pl.monsters.get(a) or {}).get('active_skill_ids',()):
        v=rs.get(str(sid),'absent')
        c=cnt[(a,sid)];c['frames']+=1;c[str(v)]+=1
        if v is True and str(sel.get('skill_id'))==str(sid):c['chosen_when_ready']+=1
        if v is True and sel.get('skill_id') is not None and str(sel.get('skill_id'))!=str(sid):c['other_chosen_when_ready']+=1
    c=cnt[(a,'_')];c['accounts:'+str(acc)]+=1
rows=[]
for (a,sid),c in cnt.items():
    if sid=='_':continue
    s=pl.skills[str(sid)]
    rows.append({'monster':a,'name':name(a),'roster':a in roster,'slot':s['slot'],'skill':sid,'frames':c['frames'],'ready':c['True'],
                 'cool':c['False'],'absent':c['absent'],'chosen':c['chosen_when_ready'],'lost':c['other_chosen_when_ready'],
                 'block':pl.static_block(a,sid)})
out=os.path.join(ROOT,'qa-native/skill-audit-20261205')
json.dump(static,open(os.path.join(out,'static.json'),'w',encoding='utf8'),ensure_ascii=False,indent=1)
json.dump(rows,open(os.path.join(out,'evidence.json'),'w',encoding='utf8'),ensure_ascii=False,indent=1)
print('roster+forms',len(roster),'forms',forms,'static skills',len(static),'blocked',[(r['monster'],r['name'],r['slot'],r['block']) for r in static if r['block']])
print('no icon file',[(r['monster'],r['slot']) for r in static if not r['icon']])
print('evidence actor/skill rows',len(rows))
