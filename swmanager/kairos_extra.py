"""Locate Kairos names and unlocked Abyss Hard rows; never infer a scroll position."""
import json,time
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

ORDER=('giant','dragon','death','spirit','steel','punisher')
EXTRA={'steel','punisher'}

class KairosList:
    def __init__(self,directory):
        self.root=Path(directory)/'templates/dungeon';path=self.root/'kairos_labels.json'
        self.spec=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
        self.pixels={name:np.asarray(Image.open(self.root/s['file']).convert('RGB'),np.float32) for name,s in self.spec.items()}

    @staticmethod
    def mask(a,mode):
        if mode=='dark':return (a.max(2)<135).astype('float32')
        return ((a.min(2)>145)&(a.max(2)-a.min(2)<120)).astype('float32')

    def locate(self,im,key,box):
        if key not in self.spec:return None
        x1,y1,x2,y2=map(int,box);region=np.asarray(im.crop((x1,y1,x2,y2)),np.float32)
        spec=self.spec[key];needle=self.pixels[key];h,w=needle.shape[:2]
        if region.shape[0]<h or region.shape[1]<w:return None
        mode=spec.get('mode')
        if mode:
            region,needle=self.mask(region,mode),self.mask(needle,mode)
            if needle.sum()<30:return None
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
        actual=region[y:y+h,x:x+w]
        if mode:
            union=np.logical_or(actual,needle).sum()
            score=np.logical_and(actual,needle).sum()/max(1,union)
            if score<spec.get('threshold',.86):return None
        elif 1-float(np.abs(actual-needle).mean())/255<spec.get('threshold',.95):return None
        return [int(x1+x+w/2),int(y1+y+h/2)]

    def facts(self,im):
        if not self.spec:return {}
        if not self.locate(im,'header',[410,20,610,85]) or not self.locate(im,'close',[875,20,930,90]):return {}
        choices={key:point for key in ORDER if (point:=self.locate(im,'label_'+key,[205,150,374,535]))}
        # A clipped name can occur between rows. The verified Kairos header
        # and close glyph still identify the list, allowing bounded recovery.
        arrow=self.locate(im,'selected_arrow',[373,150,406,535])
        selected=[key for key,point in choices.items() if arrow and abs(point[1]-arrow[1])<28]
        target=selected[0] if len(selected)==1 else None
        hard=self.locate(im,'hard',[510,150,720,535])
        button=self.locate(im,'fight',[790,max(150,hard[1]-18),870,min(535,hard[1]+60)]) if hard else None
        unlocked=False
        if button:
            a=np.asarray(im.crop((button[0]-25,button[1]-20,button[0]+25,button[1]+8)),np.float32)
            unlocked=float(((a[...,0]>160)&(a[...,1]>110)&(a[...,2]<160)).mean())>.25
        facts={'state':'dungeon_list','dungeon':target,'dungeon_choices':choices,
               'hard_visible':bool(hard),'hard_unlocked':unlocked,'hard_locked':False,
               'kairos_scrolling':True}
        if unlocked:facts['hard_xy']=button
        return facts

def route_point(name,facts):
    if name in {'deselect_village','village_drag_up'}:return facts.get('deselect_xy')  # 2026-11-27 / 12-13 verified empty ground
    if name=='open_map_cairos':return facts.get('cairos_xy')
    if name=='close_repeat_busy':return facts.get('ok_xy')  # 2026-12-18 '연속전투 진행 중' notice [확인]  # 2026-12-06 panned world map (None = profile point)
    if name.startswith('choose_'):
        key=name.removeprefix('choose_')
        return facts.get('hard_xy') if key=='hard' else (facts.get('dungeon_choices') or {}).get(key)
    if name.startswith('dungeon_scroll_'):
        return [690,430 if name.endswith('down') else 240] if 'stage' in name else [260,430 if name.endswith('down') else 240]
    return None

def scroll_route(target,facts):
    if target in (facts.get('dungeon_choices') or {}):return None
    choices=facts.get('dungeon_choices') or {}
    visible=[ORDER.index(k) for k in choices if k in ORDER]
    current=facts.get('dungeon')
    if not visible and current in ORDER:visible=[ORDER.index(current)]
    down=bool(visible and ORDER.index(target)>min(visible))
    return 'dungeon_scroll_list_'+('down' if down else 'up')

def scroll_ready(worker,name,o,now):
    if not name.startswith('dungeon_scroll_'):return True
    if (worker.operation or worker.store.unresolved(worker.id) or worker.paused.is_set()
            or worker.emergency.is_set() or worker.stop.is_set() or worker.store.flag(worker.id,'manual_pause')):return False
    if not callable(getattr(worker.device,'drag',None)):
        worker.pause('dungeon_scroll_unavailable');return False
    previous=getattr(worker,'_kairos_scroll',{})
    if now-previous.get('at',-1e9)<1.5:return False
    token=json.dumps([name,o.facts],sort_keys=True)
    limit=3 if o.facts.get('dungeon_choices') or o.facts.get('dungeon') else 8
    if previous.get('token')==token and previous.get('count',0)>=limit:
        worker.pause('dungeon_scroll_unverified');return False
    return True

def record_scroll(worker,name,o,now):
    if name.startswith('dungeon_scroll_'):
        token=json.dumps([name,o.facts],sort_keys=True);old=getattr(worker,'_kairos_scroll',{})
        worker._kairos_scroll=dict(token=token,at=now,count=old.get('count',0)+1 if old.get('token')==token else 1)
