"""Montage of the skill panel for the top near-miss frames of each skill (from nearmiss.json) + recorded ready value."""
import json,os,sys
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0,ROOT)
from PIL import Image,ImageDraw
from swmanager.world_arena_screen import normalized
ED=os.path.join(ROOT,'data-runtime/world-arena-evidence')
nm=json.load(open(os.path.join(ROOT,'qa-native/skill-audit-20261205/nearmiss.json'),encoding='utf8'))
rows=[]
for key,v in nm.items():
    a,sid=key.split('/')
    for sc,rel in v['near_miss'][:2]:
        base=os.path.join(ED,rel.replace(chr(92),'/'))
        d=json.load(open(base+'.json',encoding='utf8'))['frame']
        rs={str(k):x for k,x in (d.get('ready_skills') or {}).items()}
        im=Image.fromarray(normalized(Image.open(base+'.jpg').convert('RGB'))).crop((590,465,1000,570))
        rows.append((key,sc,rs.get(sid,'absent'),d.get('actor_id'),im))
W=410;H=105+18
out=Image.new('RGB',(W*3,H*((len(rows)+2)//3)),'white');dr=ImageDraw.Draw(out)
for i,(key,sc,val,actor,im) in enumerate(rows):
    x=(i%3)*W;y=(i//3)*H
    dr.text((x+3,y+2),'%s %.3f %s'%(key,sc,val),fill='black');out.paste(im,(x,y+18))
out.save(os.path.join(ROOT,'qa-native/skill-audit-20261205/nearmiss-montage.png'));print(len(rows),out.size)
