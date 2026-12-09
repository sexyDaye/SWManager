"""Per-turn: for each roster skill (slot>1), turns where it was read ready and the plan chose skill 1 (lost_to_basic),
with the selection reason; plus turns where the actor panel was unverified (transform suspects)."""
import json,glob,os,sys,collections
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0,ROOT)
from swmanager.skill_catalog import SkillPlanner
pl=SkillPlanner.load(os.path.join(ROOT,'data-reference/swarfarm/catalog.json'))
since=float(sys.argv[1]) if len(sys.argv)>1 else 0
turns={}
for j in glob.glob(os.path.join(ROOT,'data-runtime/world-arena-evidence/*/*.json')):
    if os.path.getmtime(j)<since:continue
    try:d=json.load(open(j,encoding='utf8'))
    except Exception:continue
    f=d.get('frame') or {};sel=d.get('selection') or {}
    if f.get('stage')!='turn' or not f.get('actor_id') or not sel.get('skill_id'):continue
    # the stored selection must belong to THIS frame's turn (a new turn's first frame still carries the old one)
    if sel.get('token')!='%s:%s'%(f.get('match_id'),f.get('stage_id')):continue
    key=(f.get('match_id'),f.get('stage_id'),f.get('actor_id'))
    if key in turns:continue
    turns[key]=(d.get('account') or f.get('account'),str(f['actor_id']),{str(k):v for k,v in (f.get('ready_skills') or {}).items()},sel,j)
lost=collections.defaultdict(list);ready_turns=collections.Counter();used=collections.Counter()
for key,(acc,a,rs,sel,j) in turns.items():
    chosen=str(sel.get('skill_id'));cs=pl.skills.get(chosen,{}).get('slot')
    for sid in (pl.monsters.get(a) or {}).get('active_skill_ids',()):
        s=pl.skills[str(sid)]
        if s['slot']<=1 or rs.get(str(sid)) is not True:continue
        ready_turns[(a,sid)]+=1
        if chosen==str(sid):used[(a,sid)]+=1
        elif cs==1:lost[(a,sid)].append((acc,os.path.relpath(j[:-5],os.path.join(ROOT,'data-runtime/world-arena-evidence')),(sel.get('reason') or '')[:60]))
rows=sorted(ready_turns,key=lambda k:-len(lost[k]))
print('turns',len(turns))
for k in rows:
    if not lost[k]:continue
    s=pl.skills[str(k[1])]
    print(k[0],pl.monsters[k[0]]['name'],'S%d'%s['slot'],k[1],s['name'],'| ready turns',ready_turns[k],'used',used[k],'LOST TO BASIC',len(lost[k]),'| block',pl.static_block(k[0],k[1]),'| e.g.',lost[k][0])
json.dump({'%s/%s'%k:v for k,v in lost.items()},open(os.path.join(ROOT,'qa-native/skill-audit-20261205/lost_to_basic.json'),'w',encoding='utf8'),ensure_ascii=False,indent=0)
