"""Panel near-miss scan: for every roster actor turn frame where a slot>1 active skill was NOT read ready
(absent/False), score that skill's icon (plain + glow variants) in every skill box. A best score .78-.90 with no
cooldown digit = the screen likely showed it usable but the panel missed it (Lamiella glow type)."""
import json,glob,os,sys,collections,random
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0,ROOT)
import numpy as np,cv2
from PIL import Image
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena_screen import SkillPanel,SKILL_BOXES,EXTRA_SKILL_BOXES,normalized
p=json.load(open(os.path.join(ROOT,'profiles/rta-local-account2.json'),encoding='utf8'))
pl=SkillPlanner.load(os.path.join(ROOT,p['catalog']))
ids=set()
for f in ('rta-local-account1.json','rta-local-account2.json','world-arena-account3.json'):
    ids|=set(map(str,json.load(open(os.path.join(ROOT,'profiles',f),encoding='utf8'))['favorites']))
panel=SkillPanel(pl.catalog,os.path.join(ROOT,p['skill_icons']),sorted(ids))
BOXES=list(SKILL_BOXES)+list(EXTRA_SKILL_BOXES)
def score(sample,sid):
    best=0
    refs=[r for s,r in [(sid,panel.references.get(sid))]+list(panel.variants) if s==sid and r is not None]
    for ref in refs:
        sc=[]
        for x1,y1,x2,y2 in ((14,15,45,42),(15,60,48,85),(62,58,85,85)):
            patch=ref[y1:y2,x1:x2];scene=sample[max(0,y1-6):y2+6,max(0,x1-6):x2+6]
            sc.append(cv2.minMaxLoc(cv2.matchTemplate(scene,patch,cv2.TM_CCOEFF_NORMED))[1])
        best=max(best,float(np.mean(sc)))
    return best
frames=collections.defaultdict(list)
for j in glob.glob(os.path.join(ROOT,'data-runtime/world-arena-evidence/*/*.json')):
    try:d=json.load(open(j,encoding='utf8'))
    except Exception:continue
    f=d.get('frame') or {}
    a=str(f.get('actor_id'))
    if f.get('stage')!='turn' or a not in pl.monsters or not os.path.exists(j[:-5]+'.jpg'):continue
    rs={str(k):v for k,v in (f.get('ready_skills') or {}).items()}
    for sid in pl.monsters[a]['active_skill_ids']:
        if pl.skills[str(sid)]['slot']>1 and rs.get(str(sid)) is not True:frames[(a,sid)].append(j[:-5])
random.seed(5)
out={}
for (a,sid),lst in sorted(frames.items()):
    sample=random.sample(lst,min(25,len(lst)));near=[]
    for base in sample:
        im=normalized(Image.open(base+'.jpg').convert('RGB'))
        sc=max(score(cv2.GaussianBlur(cv2.resize(im[y1:y2,x1:x2],(100,100)).astype(np.float32),(3,3),0),sid) for x1,y1,x2,y2 in BOXES)
        if .78<=sc<.90:near.append((round(sc,3),os.path.relpath(base,os.path.join(ROOT,'data-runtime/world-arena-evidence'))))
    out['%s/%s'%(a,sid)]={'not_ready_frames':len(lst),'sampled':len(sample),'near_miss':sorted(near,reverse=True)}
    if near:print(a,pl.monsters[a]['name'],'S%d'%pl.skills[str(sid)]['slot'],sid,'not-ready',len(lst),'sampled',len(sample),'NEAR-MISS',len(near),near[:2])
json.dump(out,open(os.path.join(ROOT,'qa-native/skill-audit-20261205/nearmiss.json'),'w',encoding='utf8'),ensure_ascii=False,indent=0)
print('done',len(out),'skills')
