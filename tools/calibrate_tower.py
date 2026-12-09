"""Calibrate only from visually checked Trial of Ascension frames."""
import json
from pathlib import Path
from PIL import Image,ImageOps
import numpy as np,cv2
ROOT=Path(__file__).resolve().parents[1]/'profiles/templates/tower'
SIZE=(1000,562);rules={}

# Defeat and victory share the Trial title and result boost badges. Preserve
# a separate banner so those shared anchors can never mark defeat as cleared.
defeat_source=ROOT/'defeated_hard_67_live.png'
if defeat_source.exists():
    Image.open(defeat_source).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS).crop((315,61,685,118)).save(ROOT/'reward_defeat.png')
retry_source=ROOT/'defeated_retry_hard_67_live.png'
if retry_source.exists():
    retry_image=Image.open(retry_source).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
    retry_image.crop((251,291,351,319)).save(ROOT/'defeat_retry.png')
    retry_image.crop((630,291,735,319)).save(ROOT/'defeat_leave.png')
def rule(state,source,boxes,facts=None,canonical=None):
    path=ROOT/(source+'.png')
    if not path.exists():return
    im=Image.open(path).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS);anchors=[]
    for i,box in enumerate(boxes):
        name=f'{state}_{i}.png';im.crop(box).save(ROOT/name)
        anchors.append({'file':name,'roi':box,'threshold':.965})
    rules[state]={'anchors':anchors,'facts':facts or {},'state':canonical or state}
rule('tower_completed_world_live','world_after_hard100_live',[[489,80,597,107],[679,171,787,201],[918,497,979,547]],{'tower_back_xy':[948,520]},canonical='dungeon_map')
rule('tower_choice','choice',[[298,120,385,148],[545,350,740,416],[239,350,440,417]])
rule('tower_choice_user_20261015','choice_user_20261015',[[298,120,385,148],[610,120,705,148],[239,350,440,417]],canonical='tower_choice')
for a in rules.get('tower_choice_user_20261015',{}).get('anchors',[]):a['glyph']=True
if 'tower_choice_user_20261015' in rules:
    # Two distinct headers remain strict. Long small-print text loses more
    # antialiasing pixels on small windows; it is the third independent cue.
    rules['tower_choice_user_20261015']['anchors'][2]['glyph_threshold']=.68
rule('tower_pass_offer','tower_pass_offer',[[272,28,758,61],[292,139,505,165],[844,13,889,52]],{'close_verified':True,'close_xy':[866,29]},'dungeon_promotion')
rule('tower_pass_offer_final_live','pass_offer_final_live',[[253,29,755,62],[315,63,691,88],[850,9,890,49]],{'close_verified':True,'close_xy':[866,29]},'dungeon_promotion')
for a in rules.get('tower_pass_offer_final_live',{}).get('anchors',[]):a['threshold']=.95
rule('trial_charge_method','energy_method_trial',[[367,191,635,242],[356,329,452,365],[726,139,760,172]],{'trial_energy':True},'charge_method')
rule('tower_pause','pause_after_fold',[[439,231,562,267],[48,209,157,236],[49,268,153,293]])
rule('tower_pause_live_20261016','pause_hard_67_live',[[439,231,562,267],[48,209,157,236],[49,268,153,293]],canonical='tower_pause')
for a in rules.get('tower_pause_live_20261016',{}).get('anchors',[]):a['glyph']=True
rule('tower_modes_complete','modes_normal_complete',[[289,326,387,357],[303,395,374,426],[307,462,369,491]],canonical='tower_modes')
rule('tower_modes','modes',[[293,323,375,359],[301,393,372,427],[308,459,369,491]])
rule('tower_map_normal_complete','map_normal_complete',[[432,34,563,64],[136,499,229,521],[327,103,423,239],[470,142,541,206]],{'mode':'normal','mode_complete':True},'tower_map')
for mode in ('normal','hard'):
    rule('tower_map_'+mode,'map_'+mode,[[432,34,563,64],[127,73,240,104],[136,499,229,521]],{'mode':mode},'tower_map')
    rule('tower_map_'+mode+'_capture','map_'+mode+'_capture',[[432,34,563,64],[127,73,240,104],[136,499,229,521]],{'mode':mode},'tower_map')
rule('tower_modes','modes',[[293,323,375,359],[301,393,372,427],[308,459,369,491]])
rule('tower_map_hard_start','map_hard_start',[[432,34,563,64],[127,73,240,104],[136,499,229,521]],{'mode':'hard'},'tower_map')
rule('tower_preparation','preparation_normal_1',[[816,472,920,495],[463,163,532,211],[844,65,965,90]])
rule('tower_preparation_capture','preparation_normal_61',[[816,472,920,495],[463,163,532,211],[844,65,965,90]],canonical='tower_preparation')
rule('tower_preparation_small_20261016','preparation_hard_61_small',[[815,472,925,495],[463,163,532,211],[844,65,965,90]],canonical='tower_preparation')
for a in rules.get('tower_preparation_small_20261016',{}).get('anchors',[]):a['glyph']=True
rule('tower_preparation_final_retry','preparation_hard_100',[[462,163,532,211],[816,398,923,429],[815,472,925,503],[408,5,520,35]],{'auto_progress':False,'single_start_verified':True},canonical='tower_preparation')
for a in rules.get('tower_preparation_final_retry',{}).get('anchors',[]):a['glyph']=True
rule('tower_battle','battle_auto',[[867,86,960,103],[22,510,49,538]])
for a in rules['tower_battle']['anchors']:a['glyph']=True
rule('tower_battle_final_single','battle_final_single',[[853,35,918,63],[21,510,49,538],[174,510,198,539]],canonical='tower_battle')
for a in rules.get('tower_battle_final_single',{}).get('anchors',[]):a['glyph']=True
rule('tower_battle_boss','battle_boss_50',[[867,166,960,183],[22,510,49,538]],canonical='tower_battle')
if 'tower_battle_boss' in rules:
    for a in rules['tower_battle_boss']['anchors']:a['glyph']=True
for label,box in [('80',[875,112,939,141]),('100',[854,110,920,142])]:
    key='tower_battle_boss_bar_'+label
    rule(key,'battle_boss_'+label,[box,[21,510,49,538],[30,10,950,13]],canonical='tower_battle')
    if key in rules:
        for a in rules[key]['anchors'][:2]:a['glyph']=True
rule('tower_summary','summary_normal_10',[[259,291,337,319],[640,291,744,319]],{'next_available':True})
rule('tower_summary_settled','summary_normal_20',[[260,291,337,319],[632,291,733,319]],{'next_available':True},canonical='tower_summary')
rule('tower_summary_common','summary_normal_20',[[632,291,733,319],[675,475,740,511]],canonical='tower_summary')
rule('tower_summary_small_20261016','summary_hard_60_small',[[260,291,337,319],[632,291,733,319]],{'next_available':True},canonical='tower_summary')
for a in rules.get('tower_summary_small_20261016',{}).get('anchors',[]):a['glyph']=True
rule('tower_summary_live_20261016','summary_hard_90_live',[[260,291,337,319],[632,291,733,319]],{'next_available':True},canonical='tower_summary')
for a in rules.get('tower_summary_live_20261016',{}).get('anchors',[]):a['glyph']=True
rule('tower_loot_item100','reward_item_hard100_live',[[305,234,696,339],[391,145,644,178],[466,455,535,488],[674,121,702,149]],{'confirm_xy':[500,470]},canonical='tower_loot')
for a in rules.get('tower_loot_item100',{}).get('anchors',[]):a['glyph']=True
rule('tower_loot_item100_border','reward_item_hard100_border',[[305,234,696,339],[391,145,644,178],[466,455,535,488],[674,121,702,149]],{'confirm_xy':[500,470]},canonical='tower_loot')
for a in rules.get('tower_loot_item100_border',{}).get('anchors',[])[:3]:a['glyph']=True
for key in ('tower_loot_item100','tower_loot_item100_border'):
    if key in rules:
        a=rules[key]['anchors'];a[0].pop('glyph',None);a[0]['threshold']=.95
        for item in a[1:3]:item['glyph']=True;item['glyph_threshold']=.65
        a[3].pop('glyph',None);a[3]['threshold']=.94
rule('tower_loot','loot_normal_10',[[449,102,558,130],[452,440,545,470],[756,104,788,140]])
rule('tower_loot_small_live','defeated_loot_hard_67_live',[[449,102,558,130],[452,440,545,470],[756,104,788,140]],canonical='tower_loot')
for a in rules.get('tower_loot_small_live',{}).get('anchors',[]):a['glyph']=True
rule('tower_chest','chest_normal_10',[[345,65,650,116],[473,186,529,218],[426,273,531,339]])
rule('tower_result','victory_normal_10',[[176,264,220,316],[837,154,887,211]])
rules['tower_result']['anchors'][0]['margin']=25
rule('tower_result_capture','chest_normal_60',[[345,65,650,116],[473,186,529,218],[837,154,887,211]],canonical='tower_result')
rule('tower_result_90_capture','victory_normal_90',[[345,65,650,116],[473,186,529,218],[837,154,887,211]],canonical='tower_result')
rule('tower_result_100_capture','chest_normal_100',[[345,65,650,116],[473,150,529,179],[837,112,887,172]],canonical='tower_result')
rule('tower_result_hard_capture','victory_hard_10',[[345,65,650,116],[473,186,529,218],[837,154,887,211]],canonical='tower_result')
rule('tower_chest_hard_capture','chest_hard_30',[[345,65,650,116],[473,186,529,218],[837,154,887,211]],canonical='tower_result')
rule('tower_battle_hard_capture','battle_hard_floor_1',[[867,86,960,103],[22,510,49,538]],canonical='tower_battle')
for a in rules.get('tower_battle_hard_capture',{}).get('anchors',[]):a['glyph']=True
rule('tower_battle_99_capture','battle_floor_99',[[867,86,960,103],[22,510,49,538]],canonical='tower_battle')
for a in rules.get('tower_battle_99_capture',{}).get('anchors',[]):a['glyph']=True
rule('tower_battle_small_20261016','battle_hard_floor_58',[[854,86,983,107],[21,514,48,541]],canonical='tower_battle')
for a in rules.get('tower_battle_small_20261016',{}).get('anchors',[]):a['glyph']=True
rule('tower_loot_100','loot_normal_100',[[449,102,558,130],[452,440,545,470],[756,104,788,140]],canonical='tower_loot')
rule('tower_loot_capture','loot_normal_60',[[449,102,558,130],[452,440,545,470],[756,104,788,140]],canonical='tower_loot')
rule('tower_summary_capture','summary_normal_60',[[260,291,337,319],[632,291,733,319]],{'next_available':True},canonical='tower_summary')
rule('tower_summary_hard_capture','summary_hard_27',[[260,291,337,319],[632,291,733,319]],{'next_available':True},canonical='tower_summary')
rule('tower_energy_stop','victory_hard_27',[[345,65,650,116],[330,500,493,518],[494,500,674,518]],{'energy_shortage':True},canonical='tower_result')
# The shortage branch must precede the common result anchors.
rules={'tower_energy_stop':rules.pop('tower_energy_stop'),**rules}
im=Image.open(ROOT/'map_normal.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
im.crop((475,478,523,493)).save(ROOT/'ready_label.png')
im=Image.open(ROOT/'preparation_normal_1.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
im.crop((556,7,581,34)).save(ROOT/'floor_suffix.png')
im.crop((524,16,533,25)).save(ROOT/'floor_dash.png')
small_prep=ROOT/'preparation_hard_67.png'
if small_prep.exists():
    Image.open(small_prep).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS).crop((517,16,529,25)).save(ROOT/'floor_dash_small.png')
partial=Image.open(ROOT/'preparation_hard_partial_1.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
partial.crop((556,7,581,34)).save(ROOT/'floor_suffix_partial.png')
partial.crop((524,16,533,25)).save(ROOT/'floor_dash_partial.png')
print('Tower rules:',len(rules))
world=Image.open(ROOT/'world.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
world.crop((254,497,362,525)).save(ROOT/'tower_label.png')
world.crop((919,490,977,550)).save(ROOT/'world_back.png')

im=Image.open(ROOT/'victory_normal_10.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
im.crop((345,65,650,116)).save(ROOT/'reward_victory.png')
im.crop((473,186,529,218)).save(ROOT/'reward_label.png')
im.crop((837,154,887,211)).save(ROOT/'reward_boost.png')
im.crop((376,125,472,151)).save(ROOT/'victory_prefix.png')
im.crop((509,125,627,151)).save(ROOT/'victory_normal_suffix.png')
im100=Image.open(ROOT/'chest_normal_100.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
im100.crop((367,124,464,151)).save(ROOT/'victory_prefix_100.png')
im100.crop((516,124,634,151)).save(ROOT/'victory_normal_suffix_100.png')
hard=Image.open(ROOT/'victory_hard_10.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
hard.crop((387,125,483,151)).save(ROOT/'victory_prefix_hard.png')
hard.crop((520,125,617,151)).save(ROOT/'victory_hard_suffix.png')
live_summary=ROOT/'summary_hard_90_live.png'
if live_summary.exists():
    source=Image.open(live_summary).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
    source.crop((387,125,483,151)).save(ROOT/'victory_prefix_summary_live.png')
    source.crop((520,125,617,151)).save(ROOT/'victory_hard_suffix_summary_live.png')
hard100=ROOT/'victory_hard_100_user.png'
if hard100.exists():
    source=Image.open(hard100).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
    source.crop((527,124,623,151)).save(ROOT/'victory_hard_suffix_user100.png')
    source.crop((380,124,476,151)).save(ROOT/'victory_prefix_user100.png')
for path in list(ROOT.glob('victory_hard_[0-9]*.png'))+list(ROOT.glob('chest_hard_[0-9]*.png')):
    source=Image.open(path).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
    source.crop((387,125,483,151)).save(ROOT/('victory_prefix_'+path.stem+'.png'))
    source.crop((520,125,617,151)).save(ROOT/('victory_hard_suffix_'+path.stem+'.png'))
for path in list(ROOT.glob('victory_normal_*.png'))+list(ROOT.glob('chest_normal_*.png')):
    label=path.stem.removeprefix('victory_normal_').removeprefix('chest_normal_')
    if label.isdigit() and len(label)==2:
        source=Image.open(path).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
        source.crop((509,125,627,151)).save(ROOT/('victory_normal_suffix_'+label+'.png'))
        source.crop((376,125,472,151)).save(ROOT/('victory_prefix_'+label+'.png'))

from swmanager.numeric import glyphs
stage_source=Image.open(ROOT/'battle_floor_11.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
stage_source.crop((876,35,941,62)).save(ROOT/'stage_word.png')
boss=ROOT/'battle_boss_50.png'
if boss.exists():Image.open(boss).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS).crop((874,114,939,142)).save(ROOT/'stage_word_boss.png')
completed=Image.open(ROOT/'chest_normal_60.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS) if (ROOT/'chest_normal_60.png').exists() else None
if completed is not None:completed.crop((28,122,58,150)).save(ROOT/'repeat_complete.png')
animation=Image.open(ROOT/'repeat_icon_animation.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
animation.crop((28,67,58,96)).save(ROOT/'repeat_complete_gold.png')
rule('battle_repeat_complete','repeat_icon_animation',[[22,508,49,538],[95,508,123,538],[175,508,198,538]])
bank={}
samples=[('preparation_normal_1',(539,6,553,35),'1'),('victory_normal_10',(477,124,506,151),'10'),('preparation_normal_11',(528,5,563,35),'11'),('chest_normal_100',(468,122,516,153),'100')]
samples.append(('victory_normal_100_user',(467,124,516,151),'100'))
if small_prep.exists():samples.append(('preparation_hard_67',(531,5,563,35),'67'))
for path in list(ROOT.glob('victory_hard_[0-9]*.png'))+list(ROOT.glob('chest_hard_[0-9]*.png')):
    label=path.stem.rsplit('_',1)[-1]
    if len(label)==2:samples.append((path.stem,(487,124,517,151),label))
for path in ROOT.glob('preparation_*_*.png'):
    label=path.stem.rsplit('_',1)[-1]
    if not label.isdigit() or path.stem in {s[0] for s in samples}:continue
    im=Image.open(path).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS);points={}
    for key,region in [('floor_suffix',(520,0,690,40)),('floor_dash',(475,0,550,40))]:
        n=np.asarray(Image.open(ROOT/(key+'.png')).convert('RGB'),dtype=np.float32)
        a=np.asarray(im.crop(region),dtype=np.float32)
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,n,cv2.TM_SQDIFF))
        points[key]=(region[0]+x,n.shape[1])
    samples.append((path.stem,(sum(points['floor_dash'])+2,5,points['floor_suffix'][0],35),label))
for path in list(ROOT.glob('victory_normal_*.png'))+list(ROOT.glob('chest_normal_*.png')):
    label=path.stem.removeprefix('victory_normal_').removeprefix('chest_normal_')
    if label.isdigit() and label!='10' and len(label)==2:samples.append((path.stem,(477,124,506,151),label))
for source,box,label in samples:
    raw=Image.open(ROOT/(source+'.png')).convert('RGB')
    for size in (raw.size,SIZE,(1280,720),(1920,1080)):
        native=raw.resize(size,Image.Resampling.LANCZOS)
        for im in (native,native.resize(SIZE,Image.Resampling.LANCZOS)):
            crop=im.crop([round(v*im.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])
            for fraction in (.5,.6,.7,.8,.82,.83,.84,.85,.87,.9,.93,.95):
                gs=glyphs(crop,fraction)
                if len(gs)==len(label):
                    for char,g in zip(label,gs):bank.setdefault(char,[]).append(g.tolist())
ROOT.joinpath('digits.json').write_text(json.dumps(bank),encoding='utf-8')

bank={}
for path in list(ROOT.glob('battle_floor_*.png'))+list(ROOT.glob('battle_boss_*.png'))+list(ROOT.glob('battle_hard_floor_*.png')):
    label=path.stem.rsplit('_',1)[-1]
    raw=Image.open(path).convert('RGB')
    from swmanager.tower import TowerVision
    locator=TowerVision(ROOT.parents[1],{})
    box=locator.stage_box(raw.resize(SIZE,Image.Resampling.LANCZOS))
    if box is None:raise ValueError('Stage anchor missing: '+str(path))
    for size in (raw.size,SIZE,(1280,720),(1920,1080)):
        native=raw.resize(size,Image.Resampling.LANCZOS)
        for im in (native,native.resize(SIZE,Image.Resampling.LANCZOS)):
            crop=ImageOps.grayscale(im.crop([round(v*im.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])).convert('RGB')
            for fraction in (.55,.6,.65,.7,.75,.78,.8,.82,.83,.84,.85,.87,.9,.93):
                gs=glyphs(crop,fraction)
                if len(gs)==len(label):
                    for char,g in zip(label,gs):bank.setdefault(char,[]).append(g.tolist())
ROOT.joinpath('stage_digits.json').write_text(json.dumps(bank),encoding='utf-8')

from PIL import ImageOps
ink={}
ink_samples=[('preparation_normal_1',(535,5,556,35),'1'),('preparation_normal_11',(528,5,563,35),'11')]
if small_prep.exists():ink_samples.append(('preparation_hard_67',(531,5,563,35),'67'))
for path in ROOT.glob('preparation_*_*.png'):
    label=path.stem.rsplit('_',1)[-1]
    if not label.isdigit() or path.stem in {s[0] for s in ink_samples}:continue
    im=Image.open(path).convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
    points={}
    for key,region in [('floor_suffix',(520,0,690,40)),('floor_dash',(475,0,550,40))]:
        n=np.asarray(Image.open(ROOT/(key+'.png')).convert('RGB'),dtype=np.float32)
        a=np.asarray(im.crop(region),dtype=np.float32)
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,n,cv2.TM_SQDIFF))
        points[key]=(region[0]+x,n.shape[1])
    end=points['floor_suffix'][0];start=sum(points['floor_dash'])+2
    ink_samples.append((path.stem,(start,5,end,35),label))
for source,box,label in ink_samples:
    raw=Image.open(ROOT/(source+'.png')).convert('RGB')
    for size in (raw.size,SIZE,(1280,720),(1920,1080)):
        native=raw.resize(size,Image.Resampling.LANCZOS)
        for im in (native,native.resize(SIZE,Image.Resampling.LANCZOS)):
            crop=im.crop([round(v*im.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])
            crop=ImageOps.invert(ImageOps.grayscale(crop)).convert('RGB')
            for fraction in (.55,.65,.75,.8,.85,.9,.95):
                gs=glyphs(crop,fraction)
                if len(gs)==len(label):
                    for char,g in zip(label,gs):ink.setdefault(char,[]).append(g.tolist())
ROOT.joinpath('ink_digits.json').write_text(json.dumps(ink),encoding='utf-8')
from swmanager.tower import outlined_glyphs
outline={}
outline_samples=list(ink_samples)
outline_samples.append(('victory_normal_100_user',(465,122,516,153),'100'))
for path in list(ROOT.glob('victory_hard_[0-9]*.png'))+list(ROOT.glob('chest_hard_[0-9]*.png')):
    label=path.stem.rsplit('_',1)[-1]
    if len(label)==2:outline_samples.append((path.stem,(485,122,520,153),label))
for path in list(ROOT.glob('victory_normal_*.png'))+list(ROOT.glob('chest_normal_*.png')):
    label=path.stem.removeprefix('victory_normal_').removeprefix('chest_normal_')
    if label.isdigit() and len(label)==2:outline_samples.append((path.stem,(474,122,509,153),label))
for source,box,label in outline_samples:
    raw=Image.open(ROOT/(source+'.png')).convert('RGB')
    for size in (raw.size,SIZE,(1280,720),(1920,1080)):
        native=raw.resize(size,Image.Resampling.LANCZOS)
        for im in (native,native.resize(SIZE,Image.Resampling.LANCZOS)):
            crop=im.crop([round(v*im.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])
            for threshold in (80,95,110,125,140,155):
                gs=outlined_glyphs(crop,threshold)
                if len(gs)==len(label):
                    for char,g in zip(label,gs):outline.setdefault(char,[]).append(g.tolist())
ROOT.joinpath('outlined_digits.json').write_text(json.dumps(outline),encoding='utf-8')
pending=ROOT/'rules.pending'
pending.write_text(json.dumps(rules,indent=2),encoding='utf-8')
pending.replace(ROOT/'rules.json')
