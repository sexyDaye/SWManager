"""Build multi-anchor arena rules from captured, visually verified client frames."""
import json
from pathlib import Path
from PIL import Image
from swmanager.numeric import glyphs

ROOT=Path(__file__).resolve().parents[1]/'profiles/templates/arena'
SIZE=(1000,562)
rules={}
def rule(state, source, boxes, action=None, xy=None, wings=None):
    im=Image.open(ROOT/(source+'.png')).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
    anchors=[]
    for i,box in enumerate(boxes):
        name=f'{state}_{i}.png';im.crop(box).save(ROOT/name)
        anchors.append({'file':name,'roi':box,'threshold':.965})
    rules[state]={'anchors':anchors,'action':action,'xy':xy,'wings_roi':wings}

rule('arena_rivals','rivals9',[[105,178,205,211],[340,123,401,174],[765,118,842,177]],'arena_challenge',[800,148],[49,532,120,550])
if (ROOT/'energy_result.png').exists():
    rule('dungeon_energy_result','energy_result',[[250,163,434,200],[100,390,568,422],[913,50,953,94]],'close_energy_result',[934,80])
if (ROOT/'unsettled_rewards.png').exists():
    rule('dungeon_rewards_pending','unsettled_rewards',[[265,201,745,235],[344,313,478,369],[522,313,657,369]],'cancel_unsettled_rewards',[587,340])
if (ROOT/'other_energy_notice.png').exists():
    rule('dungeon_other_energy_notice','other_energy_notice',[[301,198,697,228],[350,330,443,365],[551,330,636,365],[723,140,757,176]],'close_other_energy_notice',[740,154])
if (ROOT/'dimension_world.png').exists():
    rule('dungeon_dimension_world','dimension_world',[[162,285,516,323],[837,117,918,150],[771,289,892,323]],'select_world_tab',[715,130])
if (ROOT/'energy_notice.png').exists():
    rule('dungeon_energy_notice','energy_notice',[[350,187,655,240],[360,330,443,365],[551,330,636,365],[723,140,757,176]],'close_energy_notice',[740,154])
if (ROOT/'energy_notice_resume.png').exists():
    rule('dungeon_energy_notice_resume','energy_notice_resume',[[341,186,666,241],[350,330,443,365],[551,330,636,365],[723,140,757,176]],'close_energy_notice',[740,154])
rule('arena_lobby','lobby10',[[20,22,205,60],[775,327,940,374]],'arena_rivals',[860,354],[49,532,120,550])
rule('arena_choice','entry_choice',[[245,128,427,158],[542,129,772,161],[285,363,445,420]],'arena_choose',[332,260])
rule('arena_preparation','preparation',[[459,162,531,206],[815,366,927,428],[814,482,926,519]],'arena_start',[867,394])
rule('arena_battle_off','battle_auto_off',[[931,16,958,63],[13,501,58,545],[164,511,201,545]],'arena_auto',[183,528])
if (ROOT/'battle_off_resume.png').exists():
    rule('arena_battle_off_resume','battle_off_resume',[[923,12,956,61],[10,497,58,544],[157,505,208,549]],'arena_auto',[182,526])
rule('arena_battle','battle_auto_off',[[931,16,958,63],[13,501,58,545],[88,513,124,542]])
rule('arena_victory','victory',[[339,60,660,149],[437,187,560,218]],'arena_reward',[495,502])
rule('arena_home_basic','home_basic',[[531,500,585,551],[623,500,690,551],[811,500,889,551]],'arena_world',[563,508],[933,87,981,103])
rule('arena_home_repeat','home_wings10',[[430,500,497,551],[523,500,592,551],[922,500,987,551]],'arena_deselect',[218,420],[933,87,981,103])
if (ROOT/'home_repeat_active.png').exists():
    rule('arena_home_repeat_active','home_repeat_active',[[430,500,497,551],[523,500,592,551],[922,500,987,551]],'arena_deselect',[218,420],[933,87,981,103])
if (ROOT/'home_wings_refresh.png').exists():
    rule('arena_home_repeat_refresh','home_wings_refresh',[[430,500,497,551],[811,500,889,551],[922,500,987,551]],'arena_deselect',None,[933,87,981,103])
rule('arena_world','world',[[43,181,168,221],[459,489,619,527],[914,490,983,547]],'arena_building',[104,138],[79,13,146,36])
if (ROOT/'world_account1.png').exists():
    rule('arena_world_account1','world_account1',[[43,181,168,221],[459,489,619,527],[914,490,983,547]],'arena_building',[104,138],[79,13,146,36])
if (ROOT/'world_resume.png').exists():
    rule('arena_world_resume','world_resume',[[45,190,162,230],[465,496,620,539],[921,499,986,550]],'arena_building',[104,138],[79,13,146,36])
for n,source in enumerate(('package_offer','package_offer2','package_offer_account1','swc_offer_resume')):
    rule('arena_offer'+str(n),source,[[962,48,984,78],[23,416,89,445],[894,526,979,548]],'close_promotion',[974,65])
if (ROOT/'swc_offer_live_20261016.png').exists():
    rule('arena_offer_live','swc_offer_live_20261016',[[962,48,984,78],[200,70,760,112],[17,470,83,497]],'close_promotion',[974,65])
ROOT.joinpath('rules.json').write_text(json.dumps(rules,indent=2),encoding='utf-8')
if (ROOT/'home_mana_selected.png').exists():
    Image.open(ROOT/'home_mana_selected.png').resize(SIZE,Image.Resampling.LANCZOS).crop((264,476,328,540)).save(ROOT/'home_clear_ground.png')
    Image.open(ROOT/'home_mana_selected.png').resize(SIZE,Image.Resampling.LANCZOS).crop((530,245,554,268)).save(ROOT/'facility_marker_running_resume.png')
if (ROOT/'home_complete_resume.png').exists():
    Image.open(ROOT/'home_complete_resume.png').resize(SIZE,Image.Resampling.LANCZOS).crop((510,246,535,270)).save(ROOT/'facility_marker_complete_resume.png')
Image.open(ROOT/'home_wings10.png').resize(SIZE,Image.Resampling.LANCZOS).crop((962,84,986,107)).save(ROOT/'resource_plus.png')
if (ROOT/'home_complete.png').exists():
    Image.open(ROOT/'home_complete.png').resize(SIZE,Image.Resampling.LANCZOS).crop((676,168,700,191)).save(ROOT/'facility_marker.png')
if (ROOT/'home_running.png').exists():
    Image.open(ROOT/'home_running.png').resize(SIZE,Image.Resampling.LANCZOS).crop((676,168,700,191)).save(ROOT/'facility_marker_running.png')
if (ROOT/'home_complete_account1.png').exists():
    Image.open(ROOT/'home_complete_account1.png').resize(SIZE,Image.Resampling.LANCZOS).crop((724,350,752,379)).save(ROOT/'facility_marker_account1.png')
# Only glyphs whose labels were actually visible in the captured frame are added.
bank={}
for source,box,label in [('home_wings9',[933,88,983,103],'9/10'),('home_wings10',[913,87,962,103],'10/10'),('rivals9',[49,532,120,550],'9/10'),('lobby10',[49,532,120,550],'10/10'),('rivals_wings3_live',[49,532,120,550],'3/10')]:
    raw=Image.open(ROOT/(source+'.png'))
    for size in (raw.size,SIZE,(1280,720),(1920,1080)):
        im=raw.resize(size,Image.Resampling.LANCZOS)
        im=im.crop([round(v*size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])
        for fraction in (.5,.6,.7,.8,.9,.95):
            gs=glyphs(im,fraction)
            if len(gs)==len(label):
                for c,g in zip(label,gs):bank.setdefault(c,[]).append(g.tolist())
ROOT.joinpath('wing_digits.json').write_text(json.dumps(bank),encoding='utf-8')
print('Arena rules calibrated:',len(rules))

if (ROOT/'home_complete_live_20261016.png').exists():
    Image.open(ROOT/'home_complete_live_20261016.png').resize(SIZE,Image.Resampling.LANCZOS).crop((530,120,591,163)).save(ROOT/'facility_marker_complete_live_20261016.png')
