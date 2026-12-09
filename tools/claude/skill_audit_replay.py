"""Replay real turn frames through the CURRENT SkillPanel: no exception, and list every skill whose readiness
differs from the recorded frame (new True where recorded not True, and the reverse)."""
import json,os,glob,random,sys,collections
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0,ROOT)
from PIL import Image
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena_screen import SkillPanel
pl=SkillPlanner.load(os.path.join(ROOT,'data-reference/swarfarm/catalog.json'))
panels={}
for acc,f in (('account1','rta-local-account1'),('account2','rta-local-account2'),('account3','world-arena-account3')):
    p=json.load(open(os.path.join(ROOT,'profiles/%s.json'%f),encoding='utf8'));panels[acc]=SkillPanel(pl.catalog,os.path.join(ROOT,p['skill_icons']),p['favorites'])
files=glob.glob(os.path.join(ROOT,'data-runtime/world-arena-evidence/*/*.json'));random.seed(int(sys.argv[2]) if len(sys.argv)>2 else 3);random.shuffle(files)
N=int(sys.argv[1]);n=0;errors=0;diff=collections.Counter();ex={}
for j in files:
    try:d=json.load(open(j,encoding='utf8'))
    except Exception:continue
    f=d.get('frame') or {}
    if f.get('stage')!='turn' or not f.get('actor_id') or not os.path.exists(j[:-5]+'.jpg'):continue
    panel=panels.get(d.get('account') or 'account2',panels['account2']);panel.monster_ids=[str(f['actor_id'])]
    try:r=panel.describe(Image.open(j[:-5]+'.jpg').convert('RGB'))
    except Exception as e:errors+=1;print('ERR',j,e);continue
    n+=1
    rec={str(k):v for k,v in (f.get('ready_skills') or {}).items()}
    if r.get('verified'):
        for sid,v in r['ready_skills'].items():
            if (v is True)!=(rec.get(str(sid)) is True):
                k=(str(sid),'new_ready' if v is True else 'new_not_ready');diff[k]+=1;ex.setdefault(k,j[-45:])
    if n>=N:break
print('frames',n,'errors',errors)
for k,v in diff.most_common():print(k,v,ex[k])
