"""Build account 1's roster from recorded favorite draft portraits, offline."""
import json
from pathlib import Path
import numpy as np
from PIL import Image
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena import Controller
from swmanager.world_arena_live import WorldVision
from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.vision import Recognizer

root=Path(__file__).resolve().parents[1]
# Canonical identities checked against the local public asset matches and the
# account's observed roster; ambiguous lookalikes are excluded.
slots=[(0,0,'16615'),(0,1,'28613'),(0,2,'21214'),(0,4,'21513'),
       (0,5,'16115'),(0,7,'16811'),(0,8,'28311'),(1,2,'15712'),
       (1,3,'20512'),(1,4,'20614'),(1,5,'24512'),(1,6,'22611'),
       (1,7,'16813'),(1,8,'16611'),(1,9,'16613')]
im=Image.open(root/'qa-native/world-arena-20261030/pick-first.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
profile=json.loads((root/'profiles/world-arena-account3.json').read_text(encoding='utf-8'))
profile.update(account='account1',favorites=[i for r,c,i in slots],portraits={},offline_verified=False)
for r,c,identity in slots:
    path=Path('profiles/templates/world_arena/rosters/account1')/(identity+'.png')
    (root/path).parent.mkdir(parents=True,exist_ok=True)
    x=154+84*c;y=387+82*r
    im.crop((x,y,x+74,y+74)).save(root/path)
    profile['portraits'][identity]=path.as_posix()
# The old pool capture has a warning badge over this portrait; its confirmed
# bright own-pick capture supplies the unobscured live reference.
Image.open(root/'qa-native/world-arena-20261031/account1-match2-last-pick.jpg').resize((1000,562)).crop((328,152,413,238)).save(root/profile['portraits']['28311'])
profile.pop('source_sha256',None)
profile['offline_report']='qa-native/world-arena-20261031/account1-offline-contracts.json'
planner=SkillPlanner.load(root/profile['catalog'])
controller=Controller('account1',profile['favorites'],planner=planner)
controller.budget.reserve('offline-contract',30)
vision=WorldVision(root/'profiles',Recognizer(root/'profiles/account1.json').energy_bank)
adapter=WorldScreenAdapter('account1',controller,vision,profile,root)
for identity,path in profile['portraits'].items():
    assert adapter.identity(np.asarray(Image.open(root/path)))[0]==identity,identity
frame=adapter.describe(im,0)
action=controller.plan(frame,0)
assert frame['stage']=='pick' and action.kind=='pick' and action.value=='16615',(frame,action)
(root/profile['offline_report']).write_text(json.dumps({'account':'account1','favorites':profile['favorites'],
    'portrait_self_matches':len(slots),'recorded_first_pick':action.value,'maximum_ms':adapter.metrics['maximum_ms']},indent=2),encoding='utf-8')
(root/'profiles/world-arena-account1.json').write_text(json.dumps(profile,ensure_ascii=False,indent=2),encoding='utf-8')
config=json.loads((root/'config.json').read_text(encoding='utf-8'))
next(a for a in config['accounts'] if a['id']=='account1')['world_arena_profile']='profiles/world-arena-account1.json'
(root/'config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
print('Account 1: 15 recorded portrait labels saved; first-pick replay passed; live verification remains disabled.')
