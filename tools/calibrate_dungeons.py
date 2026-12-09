"""Build navigation ROIs from the manually inspected MuMu captures."""
import json
from pathlib import Path
from PIL import Image

base=Path(__file__).resolve().parents[1]
directory=base/'profiles/templates/dungeon'
specs={}
def add(name,source,roi,threshold=.95):
    image=Image.open(directory/(source+'.png')).convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
    image.crop(roi).save(directory/(name+'.png'))
    specs[name]={'roi':roi,'threshold':threshold}

add('world_text','world',[166,291,500,319])
add('world_cairos','world',[750,269,918,304])
if (directory/'actual_world.png').exists():
    for key in ('world_text','world_cairos'):
        add(key+'_actual','actual_world',specs[key]['roi'])
add('list_title','list_giant',[425,39,573,64])
add('list_names','list_giant',[222,194,346,222])
for key,source,y in [('giant','list_giant',202),('dragon','list_dragon_locked',290),('death','list_death',378)]:
    add('selected_'+key,source,[379,y-15,400,y+17],.95)
add('hard_text','list_giant',[525,452,634,480])
add('hard_text_locked','list_dragon_locked',[525,452,634,480])
add('hard_button','list_giant',[800,453,854,506])
add('hard_locked','list_dragon_locked',[807,458,847,501])
add('restart_vs','restart_giant',[463,167,535,208])
add('restart_cancel','restart_giant',[823,496,919,529])
for key in ('giant','death'):
    add('boss_'+key,'restart_'+key,[703,177,803,240],.96)
    add('boss_75_'+key,'restart_'+key,[778,247,802,265],.975)
add('repeat_30','restart_giant',[846,394,920,418])
if (directory/'restart_ten.png').exists():
    add('repeat_10','restart_ten',[846,394,920,418])
    add('restart_cancel_3','restart_ten',specs['restart_cancel']['roi'])
if (directory/'restart_dragon.png').exists():
    add('boss_dragon','restart_dragon',[703,177,803,240],.96)
    add('boss_75_dragon','restart_dragon',[778,247,802,265],.975)
add('stop_text','stop',[342,185,660,212])
add('stop_after','stop',[369,247,628,274])
add('stop_yes','stop',[374,326,449,352])
add('stop_no','stop',[545,326,631,352])
if (directory/'actual_stop.png').exists():
    for key in ('stop_text','stop_after','stop_yes','stop_no'):
        add(key+'_actual','actual_stop',specs[key]['roi'])
if (directory/'list_dragon.png').exists():
    for key in ('list_title','list_names','hard_text','hard_button'):
        add(key+'_2','list_dragon',specs[key]['roi'],.94 if key=='list_names' else .95)
    add('selected_dragon_2','list_dragon',specs['selected_dragon']['roi'],.95)
    for key in ('giant','death'):
        Image.open(directory/'selected_dragon_2.png').save(directory/('selected_'+key+'_2.png'))
        specs['selected_'+key+'_2']={'roi':specs['selected_'+key]['roi'],'threshold':.95}
if (directory/'restart_dragon.png').exists():
    for key in ('restart_vs','restart_cancel','repeat_30'):
        add(key+'_2','restart_dragon',specs[key]['roi'])
if (directory/'actual_restart_death_ten.png').exists():
    for key in ('restart_vs','restart_cancel','boss_death','boss_75_death','repeat_10'):
        add(key+'_actual','actual_restart_death_ten',specs[key]['roi'],.96 if key=='boss_death' else .95)
if (directory/'actual_restart_dragon.png').exists():
    for key in ('restart_vs','restart_cancel','boss_dragon','boss_75_dragon','repeat_30'):
        add(key+'_actual_dragon','actual_restart_dragon',specs[key]['roi'],.96 if key=='boss_dragon' else .95)
for key in ('giant','dragon','death'):
    sources=['restart_'+key]
    if key=='dragon':sources+=['actual_restart_dragon','account1_dragon_restart']
    if key=='death':sources+=['actual_restart_death_ten','account1_death_restart','account1_death_clear']
    for index,source in enumerate(sources):
        if not (directory/(source+'.png')).exists():continue
        add('title_hard_'+key+'_'+str(index),source,[365,0,640,35],.95)
        add('hard_header_'+key+'_'+str(index),source,[505,0,615,34],.95)
        if source in ('account1_dragon_restart','account1_death_restart'):
            for signal in ('restart_vs','restart_cancel','boss_'+key,'boss_75_'+key,'repeat_30'):
                add(signal+'_account1',source,specs[signal]['roi'],.96 if signal=='boss_dragon' else .95)
(directory/'navigation.json').write_text(json.dumps(specs,ensure_ascii=False,indent=2),encoding='utf-8')
if (directory/'dungeon_pass.png').exists():
    add('pass_body','dungeon_pass',[174,109,661,143],.94)
    add('pass_premium','dungeon_pass',[181,307,329,332],.94)
    add('pass_close','dungeon_pass',[963,53,985,78],.94)
    (directory/'navigation.json').write_text(json.dumps(specs,ensure_ascii=False,indent=2),encoding='utf-8')
if (directory/'event_offer.png').exists():
    add('event_close','event_offer',[952,40,990,78],.95)
    add('event_back','event_offer',[10,10,53,55],.95)
    add('event_label','event_offer',[451,337,559,368],.95)
    (directory/'navigation.json').write_text(json.dumps(specs,ensure_ascii=False,indent=2),encoding='utf-8')

for name,source,roi in [
    ('village_repeat','village',[428,525,506,550]),
    ('village_explore','village',[526,525,606,550]),
    ('village_info','village',[826,526,877,550]),
    ('village_edit','village',[925,526,969,550]),
    ('village_resource','village_basic',[836,40,869,73]),
    ('village_battle','village_basic',[540,526,585,550]),
    ('village_monster','village_basic',[626,526,696,550]),
    ('village_community','village_basic',[810,526,893,550]),
    ('map_back','scenario_map',[925,495,968,541]),
    ('map_mountain','scenario_map',[578,80,677,108]),
    ('map_forest','scenario_map',[773,170,868,197]),
    ('magic_title','magic_shop',[730,28,850,61]),
    ('magic_refresh','magic_shop',[861,90,946,118]),
    ('magic_close','magic_shop',[945,22,986,66]),
    ('active_repeat_icon','magic_shop',[418,276,462,308]),
    ('scenario_title','scenario_preparation',[350,0,658,34]),
    ('single_start','single_dragon',[820,356,919,406]),
    ('restart_vs_single','single_dragon',[463,167,535,208]),
    ('restart_cancel_single','single_dragon',[823,480,919,513]),
    ('map_list_rank','cairos_map_list',[494,103,592,130]),
    ('map_list_info','cairos_map_list',[625,103,720,130]),
    ('map_list_close','cairos_map_list',[882,35,921,73]),
    ('facility_body','village_basic',[517,420,600,474]),
    ('hard_text_map','cairos_map_list',[528,455,652,481]),
    ('hard_button_map','cairos_map_list',[800,453,854,506]),
]:
    if (directory/(source+'.png')).exists():add(name,source,roi,.94)
for key in ('village_repeat','village_explore','village_info'):
    if (directory/'village_menu_actual.png').exists():add(key+'_actual','village_menu_actual',specs[key]['roi'],.94)
(directory/'navigation.json').write_text(json.dumps(specs,ensure_ascii=False,indent=2),encoding='utf-8')

actions={'select_battle_facility':(557,447),'return_home_map':(949,522),'close_map_list':(900,52),
         'cancel_preparation':(868,510),'open_active_battle':(440,292),'open_repeat':(468,512),'open_battle_map':(564,512),'open_map_cairos':(550,483),
         'close_magic_shop':(964,43),'stop_battle':(502,485),'confirm_stop_battle':(414,343),'select_dungeon':(134,487),
         'open_cairos':(797,289),'choose_giant':(254,208),'choose_dragon':(254,297),
         'choose_death':(254,385),'choose_hard':(831,480),'set_repeat_30':(793,352),'close_promotion':(974,66)}
for path in (base/'profiles').glob('account[123].json'):
    p=json.loads(path.read_text(encoding='utf-8'))
    p['dungeon_navigation']=True
    for name,point in actions.items():p['actions'][name]=[round(point[0]*p['size'][0]/1000),round(point[1]*p['size'][1]/562)]
    path.write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8')
print('Navigation templates and account actions registered')
