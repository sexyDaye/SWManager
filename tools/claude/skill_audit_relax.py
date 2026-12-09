"""Which ready=False slot matches would flip to ready under the relaxed glow rule (score>=.86, min>=.78,
.9<=gain<=1.4, no cooldown digit)? Montage every flip for a visual check."""
import json,os,glob,random,sys
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0,ROOT)
from PIL import Image,ImageDraw
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena_screen import SkillPanel,normalized
pl=SkillPlanner.load(os.path.join(ROOT,'data-reference/swarfarm/catalog.json'))
panels={}
for acc,f in (('account1','rta-local-account1'),('account2','rta-local-account2'),('account3','world-arena-account3')):
    p=json.load(open(os.path.join(ROOT,'profiles/%s.json'%f),encoding='utf8'));panels[acc]=SkillPanel(pl.catalog,os.path.join(ROOT,p['skill_icons']),p['favorites'])
files=glob.glob(os.path.join(ROOT,'data-runtime/world-arena-evidence/*/*.json'));random.seed(11);random.shuffle(files)
N=int(sys.argv[1]) if len(sys.argv)>1 else 3000
flips=[];n=0;seen=set()
for j in files:
    try:d=json.load(open(j,encoding='utf8'))
    except Exception:continue
    f=d.get('frame') or {}
    if f.get('stage')!='turn' or not f.get('actor_id') or not os.path.exists(j[:-5]+'.jpg'):continue
    panel=panels.get(d.get('account') or 'account2',panels['account2']);panel.monster_ids=[str(f['actor_id'])]
    r=panel.describe(Image.open(j[:-5]+'.jpg').convert('RGB'));n+=1
    if r.get('verified'):
        for sid,m in r['evidence'].items():
            if r['ready_skills'].get(int(sid)) is False and not m.get('cooldown_visible') and not m.get('readiness_blocked') and not pl.skills[sid]['passive'] \
               and m['score']>=.86 and m['minimum_score']>=.78 and .9<=m['gain']<=1.4:
                key=(sid,round(m['score'],2))
                flips.append((sid,round(m['score'],3),round(m['minimum_score'],3),round(m['gain'],3),j[:-5],key in seen));seen.add(key)
    if n>=N:break
print('frames',n,'flips',len(flips))
for x in flips:print(x[:4],x[4][-40:])
show=[x for x in flips if not x[5]][:30]
if show:
    out=Image.new('RGB',(410,123*len(show)),'white');dr=ImageDraw.Draw(out)
    for i,x in enumerate(show):
        dr.text((3,i*123+2),'%s S%d %.3f/%.3f g%.2f'%(x[0],pl.skills[x[0]]['slot'],x[1],x[2],x[3]),fill='black')
        out.paste(Image.fromarray(normalized(Image.open(x[4]+'.jpg').convert('RGB'))).crop((590,465,1000,570)),(0,i*123+18))
    out.save(os.path.join(ROOT,'qa-native/skill-audit-20261205/relax-flips.png'))
