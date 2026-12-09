"""Rift Raid entry only; repeat sales and yellow recharge use the shared ledger."""
import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

INPUT_ACTIONS=frozenset({'raid_open','raid_difficulty','raid_choose_five','raid_enter',
                         'raid_repeat_30','raid_start','raid_close','raid_cancel_preparation'})
INPUT_SPACING=1.2

def input_ready(w,name,o,now):
    """Give the stage dropdown time to open; never toggle it on every frame."""
    if name not in INPUT_ACTIONS:return True
    if (w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
            or w.store.flag(w.id,'manual_pause') or w.operation or w.store.unresolved(w.id)):return False
    prior=getattr(w,'_raid_last_input',None)
    spacing=3.0 if prior and prior['name']==name=='raid_repeat_30' else INPUT_SPACING
    if prior and now-prior['at']<spacing:return False
    key=(name,o.state,o.facts.get('raid_screen'),o.facts.get('difficulty'),o.facts.get('repeat'))
    recent=[r for r in getattr(w,'_raid_inputs',[]) if now-r['at']<30]
    w._raid_inputs=recent
    count=sum(r['key']==key for r in recent)
    if count>=3:
        w.store.event(w.id,{'kind':'raid_navigation_unacknowledged','action':name,'facts':o.facts,'attempts':count})
        w.pause('navigation_input_unacknowledged');return False
    return True

def record_input(w,name,o,now):
    if name not in INPUT_ACTIONS:return
    key=(name,o.state,o.facts.get('raid_screen'),o.facts.get('difficulty'),o.facts.get('repeat'))
    w._raid_last_input={'name':name,'at':now}
    w._raid_inputs=[r for r in getattr(w,'_raid_inputs',[]) if now-r['at']<30]+[{'key':key,'at':now}]


class RaidVision:
    def __init__(self,directory):
        root=Path(directory)/'templates/raid'
        path=root/'anchors.json'
        self.specs=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
        self.templates={name:np.asarray(Image.open(root/(name+'.png')).convert('RGB'),dtype=np.float32)
                        for name in self.specs}

    def facts(self,image,normalized=None):
        if not self.specs:return {}
        im=normalized if normalized is not None else image.resize((1000,562),Image.Resampling.LANCZOS)
        def hit(name):
            spec=self.specs[name];x1,y1,x2,y2=spec['roi'];m=3
            a=np.asarray(im.crop((max(0,x1-m),max(0,y1-m),x2+m,y2+m)).convert('RGB'),dtype=np.float32)
            t=self.templates[name];h,w=t.shape[:2]
            if spec.get('match') in {'gold_shape','dark_shape'}:
                mask=(lambda z:(z.max(2)<110).astype(np.float32)) if spec['match']=='dark_shape' else (
                    lambda z:((z[...,0]>150)&(z[...,1]>130)&(z[...,0]>z[...,2]*1.15)).astype(np.float32))
                a,t=mask(a),mask(t)
                if t.sum()<20:return False
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
                actual=a[y:y+h,x:x+w]
                return np.logical_and(actual,t).sum()/max(1,np.logical_or(actual,t).sum())>=spec['threshold']
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
            a=a[y:y+h,x:x+w]
            score=max(1-float(abs(a-t).mean())/255,
                      1-float(abs(cv2.GaussianBlur(a,(3,3),0)-cv2.GaussianBlur(t,(3,3),0)).mean())/255)
            return score>=spec['threshold']
        # Modal shortage controls take precedence over the visible preparation
        # anchors behind them; the shared shortage-return route closes them.
        if all(hit(k) for k in ('energy_notice_text','energy_notice_shop','energy_notice_close')):
            facts = {'state':'dungeon_energy_notice','arena_action':'close_energy_notice','arena_xy':[740,154],
                     'charge_shop_xy':[405,349]}
            dragon_anchors = ('energy_notice_dragon', 'energy_notice_dragon_hard')
            if all(key in self.specs and hit(key) for key in dragon_anchors):
                facts.update(dungeon='dragon', difficulty='hard')
            return facts
        if all(hit(k) for k in ('gem_warning_text','gem_warning_yes','gem_warning_no')):
            return {'state':'sale_warning','warning_confirmed':True,'raid_warning':True}
        if all(hit(k) for k in ('world_title','world_raid','world_cairos')):
            return {'state':'dungeon_world','raid_available':True}
        if all(hit(k) for k in ('prep_title','prep_five','prep_repeat_label','prep_start')):
            checked=hit('prep_checked')
            count='30' if checked and hit('prep_cost30') else '10' if not checked and hit('prep_cost10') else None
            return {'state':'restart','dungeon':'raid','difficulty':'5','repeat':count,'raid_screen':'preparation'}
        if hit('raid_title') and hit('chaos_name'):
            if hit('options_one') and hit('options_five'):
                return {'state':'dungeon_list','dungeon':'raid','raid_screen':'options'}
            if hit('raid_fight'):
                return {'state':'dungeon_list','dungeon':'raid','raid_screen':'difficulty',
                        'difficulty':'5' if hit('level_five') else 'other'}
        return {}


def preparation_verified(facts):
    return facts.get('dungeon')=='raid' and facts.get('difficulty')=='5' and facts.get('raid_screen')=='preparation'


def transition(worker,o,target):
    """None delegates common result, home and already-running transitions."""
    f=o.facts;s=o.state
    if target!='raid':
        if f.get('raid_screen') in {'difficulty','options'}:return 'raid_close',{'dungeon_world'}
        if f.get('raid_screen')=='preparation':return 'raid_cancel_preparation',{'dungeon_world','dungeon_list'}
        return None
    if s=='dungeon_world':return ('raid_open',{'dungeon_list'}) if f.get('raid_available') else ('wait',None)
    screen=f.get('raid_screen')
    if screen=='options':return 'raid_choose_five',{'dungeon_list'}
    if screen=='difficulty':
        return ('raid_enter',{'restart'}) if f.get('difficulty')=='5' else ('raid_difficulty',{'dungeon_list'})
    if screen=='preparation':
        if not preparation_verified(f):raise ValueError('raid_target_unverified')
        if str(f.get('repeat'))=='10':return 'raid_repeat_30',{'restart'}
        if str(f.get('repeat'))!='30':return 'wait',None
        return 'raid_start',{'running','battle_continue_confirm','energy_required','charge_method','dungeon_energy_notice'}
    if s=='dungeon_list':return 'close_map_list',{'dungeon_world','dungeon_map'}
    if s=='dungeon_map':return 'return_home_map',{'dungeon_home'}
    return None
