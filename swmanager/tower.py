"""Account-local Trial of Ascension. Progress is observed, never inferred."""
import json
import logging
import time
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from .numeric import read_number,_read_text,rank_glyph,bank_matrix
import re
from PIL import ImageOps
LOG=logging.getLogger('swmanager.tower')

SIZE=(1000,562)

def outlined_glyphs(image,threshold):
    # The pale digit fill is enclosed by its dark outline. Exclude the gold
    # background connected to the ROI edge, even when adjacent outlines touch.
    mask=(np.asarray(image.convert('L'))>threshold).astype('uint8')
    _,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    result=[]
    for index,(x,y,w,h,area) in enumerate(stats[1:],1):
        if x<=0 or y<=0 or x+w>=mask.shape[1] or y+h>=mask.shape[0] or w<2 or h<6 or area<5:continue
        glyph=(labels[y:y+h,x:x+w]==index).astype('uint8')
        result.append((x,cv2.resize(glyph,(20,32),interpolation=cv2.INTER_NEAREST),(x,y,w,h)))
    # 2026-12-15 21:3x account1 '시험의 탑 - 43층': at full size the outlines of '4' and '3' touched and
    # closed a small gold pocket between them (h 9 px vs 34 px digits): '4','?','3' while the 1000-px read
    # gave 43, so the two reads never agreed and the account paused (tower_preparation_unverified).
    # Digits of one number share one height; a part under 60 % of the tallest is not a digit.
    if result:
        tallest=max(r[2][3] for r in result)
        result=[r for r in result if r[2][3]>=tallest*.6]
    return [g for x,g,_ in sorted(result,key=lambda item:item[0])]

class TowerVision:
    def __init__(self,directory,bank):
        self.directory=directory;self.base_bank=bank
        self.root=Path(directory)/'templates/tower'
        path=self.root/'rules.json'
        self.rules_mtime=path.stat().st_mtime_ns if path.exists() else 0
        self.rules=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        self.templates={a['file']:np.asarray(Image.open(self.root/a['file']).convert('RGB'),dtype=np.float32)
                        for r in self.rules.values() for a in r['anchors']}
        extra=json.loads((self.root/'digits.json').read_text()) if (self.root/'digits.json').exists() else {}
        ink_path=self.root/'ink_digits.json'
        self.ink_bank={k:np.asarray(v,dtype=bool) for k,v in json.loads(ink_path.read_text()).items()} if ink_path.exists() else {}
        for k,v in bank.items():
            if k not in self.ink_bank:self.ink_bank[k]=v
        self.bank={key:np.asarray(list(bank.get(key,[]))+extra.get(key,[]),dtype=bool) for key in bank.keys()|extra.keys()}
        outline_path=self.root/'outlined_digits.json'
        self.outline_bank={k:np.asarray(v,dtype=bool) for k,v in json.loads(outline_path.read_text()).items()} if outline_path.exists() else {}
        for k,v in bank.items():
            if k not in self.outline_bank:self.outline_bank[k]=v
        self.special={p.stem:np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                      for p in self.root.glob('*.png') if p.stem in {'tower_label','world_back','ready_label','floor_suffix','floor_dash','repeat_complete'}
                      or p.stem.startswith(('ready_label_','victory_prefix','victory_normal_suffix','victory_hard_suffix','repeat_complete_','floor_suffix_','floor_dash_','reward_victory','reward_defeat','reward_label','reward_boost','defeat_retry','defeat_leave'))}
        stage=self.root/'stage_word.png'
        shortage=self.root/'energy_shortage_label_20261115.png'
        if shortage.exists():self.special['energy_shortage_label']=np.asarray(Image.open(shortage).convert('RGB'),dtype=np.float32)
        self.stage_words=[np.asarray(Image.open(p).convert('RGB')) for p in self.root.glob('stage_word*.png')]
        stage_digits=self.root/'stage_digits.json'
        self.stage_bank={k:np.asarray(v,dtype=bool) for k,v in json.loads(stage_digits.read_text()).items()} if stage_digits.exists() else {}
        from .tower_text import TowerText
        self.text=TowerText()
        from .tower_failure import FailureVision
        self.failure=FailureVision()
        # 2026-11-11 speed: the engine clears this when no Trial task runs, so
        # unknown frames stop spawning PowerShell OCR every 5 s per account.
        self.failure_enabled=getattr(self,'failure_enabled',True)
        self._edge_cache={};self._locate_memo=None   # templates may have reloaded

    def stage_box(self,im):
        if not self.stage_words:return None
        def white(a):return ((a[...,0]>170)&(a[...,1]>170)&(a[...,2]>150)&(np.ptp(a.astype(int),axis=2)<85)).astype('float32')
        region=white(np.asarray(im.crop((830,15,995,160))))
        best=None
        for word in self.stage_words:
            needle=white(word);h,w=needle.shape
            _,_,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_CCORR_NORMED))
            current=region[y:y+h,x:x+w];union=np.logical_or(current,needle).sum()
            score=np.logical_and(current,needle).sum()/max(1,union)
            if score>=.72 and (best is None or score>best[0]):best=(score,(830+x+w+1,15+y-7,1000,15+y+h+7))
        return best[1] if best else None

    def world_facts(self,im):
        point=self.locate(im,'tower_label',(0,60,1000,545),.94)
        back=self.locate(im,'world_back',(910,475,995,561),.96)
        result={}
        if point:
            x,y,w,h=point;result['tower_xy']=[x+w//2,y-35]
        if back:
            x,y,w,h=back;result['tower_back_xy']=[x+w//2,y+h//2]
        return result

    def facts(self,image,normalized=None,allow_failure=True):
        path=self.root/'rules.json'
        if path.exists() and path.stat().st_mtime_ns!=self.rules_mtime:self.__init__(self.directory,self.base_bank)
        if not self.rules:return {}
        im=normalized if normalized is not None else image.resize(SIZE,Image.Resampling.LANCZOS)
        prefix=self.locate(im,'victory_prefix',(260,115,540,161),.94)
        if prefix and self.outline_match(im,'reward_defeat',(260,40,740,125)):
            facts={'state':'tower_defeat_wait','defeat_verified':True,'trial_title_verified':True}
            for mode in ('normal','hard'):
                suffix=self.locate(im,'victory_'+mode+'_suffix',(450,115,740,161),.95)
                if not suffix:continue
                facts['mode']=mode
                floor=self.number(image,im,(prefix[0]+prefix[2]+2,124,suffix[0]-3,151))
                if floor is None:floor=self.number(image,im,(prefix[0]+prefix[2],122,suffix[0],153),outlined=True)
                if type(floor) is int and 1<=floor<=100:facts['failed_floor']=floor
            if self.locate(im,'reward_boost',(810,130,905,230),.94):
                facts.update(state='tower_defeat_result',continue_xy=[496,491])
                return facts
            retry=self.locate(im,'defeat_retry',(190,270,440,340),.94)
            leave=self.locate(im,'defeat_leave',(570,270,790,340),.94)
            if retry and leave:
                x,y,w,h=retry
                facts.update(state='tower_defeat',failure_verified=True,retry_xy=[x+w//2,y+h//2])
                return facts
            retry=self.failure.facts(image,im) if allow_failure and self.failure_enabled else {}
            if retry:facts.update(retry)
            return facts
        for state,rule in self.rules.items():
            if rule.get('active_only') and not self.failure_enabled:continue
            def hit(a):
                x1,y1,x2,y2=a['roi'];m=a.get('margin',3)
                region=np.asarray(im.crop((x1-m,y1-m,x2+m,y2+m)),dtype=np.float32)
                needle=self.templates[a['file']];h,w=needle.shape[:2]
                if a.get('glyph'):
                    def mask(v):return ((v[...,0]>180)&(v[...,1]>160)&(v[...,2]>120)&(np.max(v,axis=2)-np.min(v,axis=2)<100)).astype(np.float32)
                    reg=mask(region);n=mask(needle)
                    _,_,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(reg,n,cv2.TM_CCORR_NORMED))
                    current=reg[y:y+h,x:x+w]
                    union=np.logical_or(current,n).sum()
                    return union>=25 and np.logical_and(current,n).sum()/union>=a.get('glyph_threshold',.72)
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
                return 1-float(np.mean(np.abs(region[y:y+h,x:x+w]-needle)))/255>=a.get('threshold',.965)
            if not all(hit(a) for a in rule['anchors']):continue
            facts=dict(rule.get('facts',{}));facts['state']=rule.get('state',state)
            complete=self.locate(im,'repeat_complete',(15,35,80,215),.95)
            if not complete:
                # 2026-11-13 user: the glowing icon on Trial screens was missed
                # (.95 plain match). Masked round-icon match, shared with Arena/RTA.
                from .completion_badge import locate as badge
                complete=badge(im,(5,30,90,260))
            if facts['state']=='battle_repeat_complete' and not complete:continue
            if complete:
                x,y,w,h=complete;facts['repeat_complete_xy']=[x+w//2,y+h//2]
            if facts['state'] in {'tower_result','tower_chest','tower_summary'}:
                prefix=self.locate(im,'victory_prefix',(260,115,540,161),.95)
                if prefix:facts['trial_title_verified']=True
                if not prefix:
                    title=self.text.facts(image,im,(320,117,700,158),'result')
                    if not title:continue
                    facts.update(title)
                for mode in (('normal','hard') if prefix else ()):
                    suffix=self.locate(im,'victory_'+mode+'_suffix',(450,115,740,161),.95)
                    if not suffix:continue
                    facts['mode']=mode;facts['trial_title_verified']=True
                    x,y,w,h=prefix;sx,sy,sw,sh=suffix
                    floor=self.number(image,im,(x+w+2,124,sx-3,151))
                    if floor is None:floor=self.number(image,im,(x+w,122,sx,153),outlined=True)
                    if floor is not None and 1<=floor<=100:
                        facts['mode']=mode;facts['cleared_floor']=floor
                if 'cleared_floor' not in facts:
                    facts.update(self.text.facts(image,im,(320,117,700,158),'result'))
                if facts['state'] in {'tower_result','tower_chest'}:
                    # Reward chests breathe and enlarge. The registered title
                    # and actual mode/floor remain mandatory; the chest itself
                    # has a large gold body and purple gems in the central ROI.
                    a=np.asarray(im.crop((340,200,660,470))).astype(int)
                    gold=(a[...,0]>210)&(a[...,1]>160)&(a[...,2]<120)
                    gems=(a[...,0]>150)&(a[...,2]>140)&(a[...,1]<140)
                    if gold.sum()>6000 and gems.sum()>250:
                        yy,xx=np.where(gold)
                        if np.ptp(xx)>130 and np.ptp(yy)>120:
                            facts['state']='tower_chest';facts['chest_verified']=True
                facts['continue_xy']=[496,491]
            if facts['state']=='tower_map':
                a=np.asarray(im.crop((139,499,225,521))).astype(int)
                green=int(((a[...,1]>a[...,0]*1.15)&(a[...,1]>a[...,2]*1.3)&(a[...,1]>100)).sum())
                orange=int(((a[...,0]>160)&(a[...,1]<a[...,0]*.8)&(a[...,1]>65)&(a[...,2]<130)).sum())
                purple=int(((a[...,0]>100)&(a[...,2]>100)&(a[...,1]<a[...,0]*.75)&(a[...,1]<a[...,2]*.75)).sum())
                observed_mode='hell' if purple>=35 and purple>max(green,orange)*2 else 'normal' if green>=35 and green>orange*2 else 'hard' if orange>=35 and orange>green*2 else None
                if observed_mode!=facts.get('mode'):continue
                point=self.locate(im,'ready_label',(110,65,900,540),.94)
                if point:
                    x,y,w,h=point;facts['ready_xy']=[x+w//2,y-12];facts['ready_verified']=True
                    floor=self.number(image,im,(x-6,y-32,x+w+6,y-3),gray=True,ready=True)
                    if floor is not None and 1<=floor<=100:facts['floor']=floor
            if facts['state']=='tower_battle':
                box=self.stage_box(im)
                floor=self.number(image,im,box,gray=True,stage=True) if box else None
                if floor is not None and 1<=floor<=100:facts['floor']=floor
                elif box:facts.update(self.text.facts(image,im,(830,max(0,box[1]-2),995,box[3]+2),'stage'))
                else:facts.update(self.text.facts(image,im,(830,15,995,75),'stage'))
            if facts['state']=='tower_preparation':
                facts.setdefault('auto_progress',True)
                suffix=self.locate(im,'floor_suffix',(520,0,690,40),.94)
                dash=self.locate(im,'floor_dash',(475,0,550,40),.96)
                if suffix and dash:
                    x,y,w,h=suffix;dx,dy,dw,dh=dash
                    floor=self.number(image,im,(dx+dw+2,5,x,35),outlined=True)
                    if floor is not None and 1<=floor<=100:facts['floor']=floor
                if 'floor' not in facts:facts.update(self.text.facts(image,im,(330,0,685,41),'preparation'))
                # Count occupied card slots without depending on monster identity.
                occupied=[]
                for x,y in ((110,104),(211,104),(313,104),(160,212),(263,212)):
                    a=np.asarray(im.crop((x,y,x+80,y+20)))
                    a=a.astype(int)
                    stars=(a[...,0]>160)&(((a[...,2]>90)&(a[...,1]<a[...,0]*.8))|((a[...,1]>140)&((a[...,2]<130)|(np.ptp(a,axis=2)<65))))
                    portrait=np.asarray(im.crop((x,y+22,x+78,y+76))).astype(float)
                    occupied.append(bool(int(stars.sum())>=80 and portrait.std(axis=(0,1)).mean()>20))
                facts['team_count']=int(sum(occupied))
            if facts.get('state') in {'tower_result','tower_chest','tower_summary'} and self.locate(im,'energy_shortage_label',(310,485,700,525),.97):
                facts['energy_shortage']=True
            return facts
        # Reward recovery is independent of floor OCR. A chest alone is not
        # enough: verify Trial text and an independent result-only boost badge.
        prefix=self.locate(im,'victory_prefix',(260,115,540,161),.94)
        if (prefix
                and (self.outline_match(im,'reward_victory',(310,45,690,125))
                     or self.locate(im,'reward_boost',(810,130,905,230),.94))):
            result={'state':'tower_result','result_verified':True,'trial_title_verified':True,'continue_xy':[496,491]}
            for mode in ('normal','hard'):
                suffix=self.locate(im,'victory_'+mode+'_suffix',(450,115,740,161),.95)
                if suffix:
                    result['mode']=mode
                    floor=self.number(image,im,(prefix[0]+prefix[2]+2,124,suffix[0]-3,151))
                    if floor is None:floor=self.number(image,im,(prefix[0]+prefix[2],122,suffix[0],153),outlined=True)
                    if type(floor) is int and 1<=floor<=100:result['cleared_floor']=floor
            a=np.asarray(im.crop((330,195,675,475))).astype(int)
            gold=(a[...,0]>210)&(a[...,1]>160)&(a[...,2]<120)
            gems=(a[...,0]>150)&(a[...,2]>140)&(a[...,1]<140)
            if gold.sum()>6000 and gems.sum()>250:
                yy,xx=np.where(gold)
                if np.ptp(xx)>130 and np.ptp(yy)>120:
                    result.update(state='tower_chest',chest_verified=True)
            if self.locate(im,'energy_shortage_label',(310,485,700,525),.97):result['energy_shortage']=True
            return result
        return self.failure.facts(image,im) if allow_failure and self.failure_enabled else {}

    def outline_match(self,im,name,box):
        needle=self.special.get(name)
        if needle is None:return False
        if name=='reward_defeat':
            # Boss backgrounds contain moving silhouettes and torch edges.
            # Match the lettering fill independently of those background edges.
            def fill(a):return ((a[...,0]>150)&(a[...,1]>130)&(a[...,2]<140)).astype('float32')
            n=fill(needle);region=fill(np.asarray(im.crop(box)))
            if np.count_nonzero(n)<200 or n.shape[0]>region.shape[0] or n.shape[1]>region.shape[1]:return False
            _,_,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(region,n,cv2.TM_CCORR_NORMED))
            current=region[y:y+n.shape[0],x:x+n.shape[1]]
            return np.logical_and(current,n).sum()/max(1,np.logical_or(current,n).sum())>=.8
        # Lighting from an animated chest changes the fill/background, while
        # the VICTORY lettering retains its contour.
        edges=lambda a:cv2.Canny(np.asarray(Image.fromarray(a.astype('uint8')).convert('L')),60,140).astype('float32')
        n=edges(needle);region=edges(np.asarray(im.crop(box)))
        if np.count_nonzero(n)<50 or n.shape[0]>region.shape[0] or n.shape[1]>region.shape[1]:return False
        return float(cv2.minMaxLoc(cv2.matchTemplate(region,n,cv2.TM_CCORR_NORMED))[1])>=.78

    def locate(self,im,name,box,threshold):
        # 2026-11-11 speed (exact): one frame asks for the same victory_prefix
        # twice (top and bottom of facts). Results are memoized per image.
        memo=getattr(self,'_locate_memo',None)
        key=(name,tuple(box),threshold)
        if memo is None or memo[0] is not im:
            memo=(im,{});self._locate_memo=memo
        if key not in memo[1]:memo[1][key]=self._locate(im,name,box,threshold)
        return memo[1][key]

    def _edge(self,key,needle):
        cache=self.__dict__.setdefault('_edge_cache',{})
        if key not in cache:
            cache[key]=cv2.Canny(cv2.cvtColor(needle.astype('uint8'),cv2.COLOR_RGB2GRAY),60,140).astype('float32')
        return cache[key]

    def _locate(self,im,name,box,threshold):
        left,top,right,bottom=box
        region=np.asarray(im.crop(box),dtype=np.float32);best=None;edge_best=None;region_edges=None
        for key,needle in self.special.items():
            if key!=name and not key.startswith(name+'_'):continue
            h,w=needle.shape[:2]
            if h>region.shape[0] or w>region.shape[1]:continue
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
            score=1-float(np.mean(np.abs(region[y:y+h,x:x+w]-needle)))/255
            if score>=threshold and (best is None or score>best[0]):best=(score,(left+x,top+y,w,h))
            if name.startswith(('victory_prefix','victory_normal_suffix','victory_hard_suffix')) and score<threshold:
                n=self._edge(key,needle)
                if np.count_nonzero(n)<50:continue
                if region_edges is None:
                    region_edges=cv2.Canny(cv2.cvtColor(region.astype('uint8'),cv2.COLOR_RGB2GRAY),60,140).astype('float32')
                _,s,_,(ex,ey)=cv2.minMaxLoc(cv2.matchTemplate(region_edges,n,cv2.TM_CCORR_NORMED))
                if s>=.8 and (edge_best is None or s>edge_best[0]):edge_best=(s,(left+ex,top+ey,w,h))
        return best[1] if best else edge_best[1] if edge_best else None

    def number(self,image,normalized,box,gray=False,outlined=False,stage=False,ready=False):
        if stage and not self.stage_bank:return None
        if not (gray or outlined or stage or ready):
            pixels=np.asarray(normalized.crop(box).convert('L'))
            if not pixels.size or np.quantile(pixels,.95)-np.quantile(pixels,.05)<8:return None
        values=[];crops=[]
        for source,roi in ((image,[round(v*image.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)]),(normalized,box)):
            crop=source.crop(roi);crops.append(crop)
            if ready:
                a=np.asarray(crop).astype(int);readings=[]
                for level in (100,120,140,160,180):
                    mask=((a[...,0]>level)&(a[...,1]>level*.55)&(a[...,0]>a[...,2]*1.8)&(a[...,1]>a[...,2]*1.5)).astype('uint8')
                    _,labels,stats,_=cv2.connectedComponentsWithStats(mask)
                    clean=np.zeros_like(mask)
                    for index,(x,y,w,h,area) in enumerate(stats[1:],1):
                        if x<=0 or y<=0 or x+w>=mask.shape[1] or y+h>=mask.shape[0] or h<6 or w<2 or area<5:continue
                        clean[labels==index]=255
                    text=_read_text(Image.fromarray(clean).convert('RGB'),self.bank,.5)
                    if text and re.fullmatch(r'\d{1,3}',text):readings.append(int(text))
                values.append(readings[0] if len(readings)>=2 and len(set(readings))==1 else None)
                continue
            if outlined:
                readings=[]
                for threshold in (80,95,110,125,140,155):
                    digits=[]
                    for glyph in outlined_glyphs(crop,threshold):
                        # 2026-12-15 design 41: one matrix product, same IoU values and order (numeric.rank_glyph).
                        if getattr(self,'_outline_digits',None) is None:
                            self._outline_digits={d:v for d,v in self.outline_bank.items() if d in '0123456789'}
                        scores=rank_glyph(glyph,bank_matrix(self._outline_digits))
                        if len(scores)<2 or scores[0][0]<.78 or scores[0][0]-scores[1][0]<.05:
                            digits=[];break
                        digits.append(scores[0][1])
                    if 1<=len(digits)<=3:readings.append(int(''.join(digits)))
                values.append(readings[0] if len(readings)>=3 and len(set(readings))==1 else None)
                continue
            if gray:crop=ImageOps.grayscale(crop).convert('RGB')
            fractions=(.55,.6,.65,.7,.75,.78,.8,.82,.85,.9,.93) if stage else (.82,.83,.84,.85,.87,.9,.93)
            readings=[_read_text(crop,self.stage_bank if stage else self.bank,f) for f in fractions]
            readings=[int(v) for v in readings if v and re.fullmatch(r'\d{1,3}',v)]
            values.append(readings[0] if len(readings)>=2 and len(set(readings))==1 else None)
        if values[0] is not None and values[0]==values[1]:return values[0]
        if outlined or stage or ready:return None
        if len(self.ink_bank)>=2:
            ink_values=[]
            for crop in crops:
                candidates=[]
                for shrink in (0,1,2):
                    roi=crop.crop((0,0,crop.width-shrink,crop.height))
                    ink=ImageOps.invert(ImageOps.grayscale(roi)).convert('RGB')
                    readings=[_read_text(ink,self.ink_bank,f) for f in (.55,.65,.75,.8,.85,.9)]
                    readings=[int(v) for v in readings if v and re.fullmatch(r'\d{1,3}',v)]
                    if len(readings)>=2 and len(set(readings))==1:candidates.append(readings[0])
                if not candidates or len(set(candidates))!=1:return None
                ink_values.append(candidates[0])
            if ink_values[0]==ink_values[1]:return ink_values[0]
        return None



class TowerCycle:
    def __init__(self,worker):
        self.w=worker
        self.task=worker.store.flag(worker.id,'tower_task') or {}
        if self.task.get('enabled') and self.task.get('stop_requested') and not self.task.get('entry_pending'):
            # 2026-11-20 account1: a Trial task finished on 11-15 stayed enabled with
            # stop_requested and mode=None; normal management later walked back into
            # the Tower (19:57, 20:15) and crashed on the mode screen. A stopped task
            # with no live requester is ended at startup.
            self.task.update(enabled=False,phase='cancelled',inflight=False)
            worker.store.flag(worker.id,'tower_task',self.task)
        if self.task.get('enabled') and self.task.get('phase')=='reconcile':self.task['entry_pending']=True
        self.request=None
        self.last_progress=time.monotonic()
        self.unknown_since=None
        self.seen_map=None

    @property
    def active(self):return bool(self.task.get('enabled'))

    def save(self):self.w.store.flag(self.w.id,'tower_task',self.task)

    ENERGY_WAIT_SECONDS=600

    def wait_for_energy(self):
        """2026-12-15 23:2x: the shop closed unbought during a Trial shortage. Wait 10 minutes for natural energy
        instead of pressing start again at once (the batch otherwise looped every 4 s)."""
        t=self.task
        t.update(energy_wait_until=time.time()+self.ENERGY_WAIT_SECONDS,inflight=False)
        t.pop('energy_detour',None);self.save()
        self.w.history.append((time.time(),'시탑 번개 부족 · 충전 불가(크리스탈 60 미만·하루 한도·설정) · 10분 자연 회복 대기'))
        LOG.info('%s tower energy wait %ds (shop closed unbought)',self.w.id,self.ENERGY_WAIT_SECONDS)

    def snapshot(self,label):
        if label not in {'normal-100','hard-100','normal-map','hard-map'}:return
        if label in self.task.get('proofs',{}) or self.w.last_image is None:return
        path=self.w.save_diagnostic('tower-'+label+'-'+time.strftime('%Y%m%d-%H%M%S')+'.png')
        if path is None:return
        self.task.setdefault('proofs',{})[label]=str(path);self.save()

    def start(self,command_id,target,callback):
        w=self.w
        if target not in {'both','normal','hard'}:raise ValueError('시험의탑은 노말/하드만 지원합니다')
        if self.active:raise ValueError('해당 계정은 시험의탑 작업을 이미 진행 중입니다')
        if w.operation or w.store.unresolved(w.id) or w.remote_ticket or w.arena_cycle.phase or w.arena_cycle.request:
            raise ValueError('진행 중 작업과 미확인 구매·판매를 먼저 확인해 주세요')
        if w.emergency.is_set():raise ValueError('긴급정지 중입니다. 먼저 재개해 주세요')
        w.resume(allow_dungeon=True)
        self.task={'enabled':True,'command_id':command_id,'target':target,'mode':'hard' if target=='hard' else 'normal',
                   'phase':'bootstrap','cleared':{},'verified_mode':None,'inflight':False,'current_floor':None}
        if getattr(getattr(w,'dimension_cycle',None),'active',False):
            self.task.update(phase='enter',background_dimension=True)
        self.request=(command_id,callback);self.last_progress=time.monotonic();self.save()

    def on_resume(self):
        self.last_progress=time.monotonic();self.unknown_since=None
        if self.active and self.task.get('phase') in {'battle','result','retry','adopt_mode','reconcile'}:
            self.task['needs_reconcile']=True;self.save()
        if self.active and getattr(getattr(self.w,'dimension_cycle',None),'active',False):
            self.task['background_dimension']=True;self.save()
        if not self.task.get('inflight') and not self.task.get('retry_pending'):self.task['verified_mode']=None
        # An interrupted launch remains pending. Resuming never resends it.

    def follow_current(self,cid,mode,callback):
        w=self.w
        if mode not in {'normal','hard','both'}:raise ValueError('시탑 노말/하드만 이어갈 수 있습니다')
        if w.operation or w.store.unresolved(w.id):raise ValueError('미확인 구매·판매를 먼저 확인해야 합니다')
        if w.remote_ticket and not w.remote_ticket['action'].startswith('dungeon:'):raise ValueError('진행 중 원격 작업을 먼저 확인해 주세요')
        w.resume(allow_dungeon=True)
        if w.activity.active:
            previous=w.activity.task.get('id');done=w.activity.callback
            w.activity.task['enabled']=False;w.activity.save()
            if done:done(previous,'cancelled',w.name+': 현재 시탑 이어가기 요청으로 복귀 예약 취소')
        if w.remote_ticket:
            w.finish_remote('cancelled',w.name+': 현재 시탑 이어가기 요청으로 던전 이동 취소')
        if w.store.flag(w.id,'dungeon_change_pending'):
            w.store.flag(w.id,'dungeon_change_pending',False)
        if self.request:
            previous,done=self.request;done(previous,'cancelled',w.name+': 현재 화면에서 이어가기 요청으로 목표 갱신')
        current=self.task.get('verified_mode') or self.task.get('mode') or 'normal'
        self.task.update(enabled=True,command_id=cid,target=mode,mode=current if mode=='both' else mode,phase='reconcile',needs_reconcile=True)
        if getattr(getattr(w,'dimension_cycle',None),'active',False):self.task['background_dimension']=True
        self.task.setdefault('cleared',{})
        self.task.setdefault('inflight',False)
        self.task.setdefault('verified_mode',None)
        self.task.pop('stop_requested',None)
        self.task.pop('return_home_after_normal_offer',None)
        self.task.pop('normal_offer_pending',None)
        self.task['entry_pending']=True
        self.request=(cid,callback);self.last_progress=time.monotonic();self.save()

    def reconcile(self,o,now):
        """Observed activity wins over a saved cursor; never send input here."""
        w=self.w;t=self.task;s=o.state;f=o.facts
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return
        if t.get('return_home_after_normal_offer'):return
        if not s.startswith('tower_'):return
        if w.operation or w.store.unresolved(w.id) or w.activity.active:return
        if w.streak<w.cfg.get('stable_frames',2):return
        # A pending new job must still bootstrap its fresh Dragon run.
        if self.active and t.get('phase')=='bootstrap':return
        mode=f.get('mode')
        if s in {'tower_defeat','tower_defeat_result','tower_defeat_wait'} and (f.get('failure_verified') or f.get('defeat_verified')):
            if not self.active:
                self.task=t={'enabled':True,'target':'both','phase':'retry','cleared':{},'inflight':False,'needs_reconcile':True}
            if mode in {'normal','hard'}:
                t.update(mode=mode,verified_mode=mode)
                failed=f.get('failed_floor')
                # Remove conflicting completion proof; defeat never proves a
                # lower floor was cleared or authorizes skipping this floor.
                if type(failed) is int and t.get('cleared',{}).get(mode,0)>=failed:
                    t['cleared'].pop(mode,None)
            self.save()
        floor=f.get('cleared_floor') if s in {'tower_result','tower_chest','tower_summary'} else f.get('floor')
        if s=='tower_map' and f.get('ready_xy') and mode in {'normal','hard'}:
            # READY is the game's actual unlocked entry, including interrupted
            # batches. It is not required to equal the saved batch end + 1.
            if t.get('target') in {'normal','hard'} and mode!=t['target']:return
            t.update(inflight=False,verified_mode=mode,mode=mode,phase='enter',needs_reconcile=False)
            if type(floor) is int and 1<=floor<=100:
                t['current_floor']=floor
                if t.get('cleared',{}).get(mode,0)>=floor:t['cleared'][mode]=floor-1
            t.pop('service',None);t.pop('suspended_by',None);t['reward_attempts']={}
            self.last_progress=now;self.unknown_since=None;self.save();w.expected=None
            return
        if s=='tower_preparation' and t.get('target')=='both' and t.get('mode')=='normal' and t.get('cleared',{}).get('normal')==100:
            # A post-reward preparation has no difficulty label. Return to the
            # map to verify Hard rather than inheriting the old Normal mode.
            t.update(mode='hard',verified_mode=None,inflight=False,phase='enter',needs_reconcile=False)
            self.save();return
        if s=='tower_preparation' and type(floor) is int and floor<t.get('cleared',{}).get(t.get('verified_mode'),0):
            t.update(verified_mode=None,inflight=False,phase='adopt_mode',needs_reconcile=True)
            self.save();return # Verify the difficulty on the actual map.
        if not self.active and s=='tower_chest' and f.get('chest_verified'):
            self.task=t={'enabled':True,'target':'both','mode':mode,'phase':'result','cleared':{},
                         'verified_mode':mode,'inflight':True,'needs_reconcile':True}
            self.save()
        if not self.active and s=='tower_battle':
            # Combat is recognizable while Stage digits are hidden by effects.
            # Adopt observation immediately; recover mode from a map/result,
            # never send a battle through the dungeon recovery planner.
            self.task=t={'enabled':True,'target':'both','mode':None,'phase':'adopt_mode',
                         'cleared':{},'verified_mode':None,'inflight':True,'current_floor':None}
            self.save()
        if self.active and s=='tower_battle' and type(floor) is int and 1<=floor<=100 and not t.get('verified_mode'):
            t.update(current_floor=floor,batch_start=((floor-1)//10)*10+1,
                     batch_end=min(100,((floor-1)//10+1)*10),updated=time.time())
            self.last_progress=now;self.save()
        if s in {'tower_result','tower_chest','tower_summary'} and f.get('trial_title_verified') and mode in {'normal','hard'} and type(floor) is not int:
            if not self.active:
                self.task=t={'enabled':True,'target':'both','cleared':{},'inflight':True}
            t.update(mode=mode,verified_mode=mode,phase='result',needs_reconcile=True,inflight=True)
            self.save()
        if type(floor) is not int or not 1<=floor<=100:return
        if not self.active and s in {'tower_preparation','tower_battle'}:
            self.task=t={'enabled':True,'target':'current','mode':None,'phase':'adopt_mode','cleared':{},
                         'verified_mode':None,'current_floor':floor,'inflight':s=='tower_battle',
                         'batch_start':((floor-1)//10)*10+1,'batch_end':min(100,((floor-1)//10+1)*10)}
            self.save()
        if mode not in {'normal','hard'}:
            mode=t.get('verified_mode')
        if mode not in {'normal','hard'}:return
        if t.get('target')=='current':t['target']=mode
        if not self.active:
            self.task=t={'enabled':True,'target':mode,'mode':mode,'phase':'reconcile','cleared':{},'inflight':False}
        if (t.get('phase')=='enter' and not t.get('inflight') and not t.get('needs_reconcile')
                and s not in {'tower_battle','tower_result','tower_chest','tower_summary'}):
            return # Preserve an explicit pending mode change.
        changed=bool(t.get('needs_reconcile') or t.get('mode')!=mode)
        if s=='tower_map':
            if t.get('needs_reconcile') and t.get('target') in {'normal','hard'} and mode!=t['target']:
                t.update(inflight=False,mode=t['target'],verified_mode=None,phase='enter',needs_reconcile=False)
                self.save();return
            changed=changed or bool(t.get('inflight') and floor!=t.get('batch_start'))
            if not changed:return
            # READY is the game's next unlocked floor. Preserve past proof,
            # but an old pending launch must not block the actual READY tile.
            t.update(inflight=False,verified_mode=mode,mode=mode,phase='enter',current_floor=floor,updated=time.time())
            if floor>1:t.setdefault('cleared',{})[mode]=max(t.get('cleared',{}).get(mode,0),floor-1)
        elif s in {'tower_result','tower_chest','tower_summary','tower_battle'}:
            changed=changed or not t.get('inflight') or not t.get('batch_start',101)<=floor<=t.get('batch_end',0)
            if not changed:return
            t.update(inflight=True,verified_mode=mode,mode=mode,batch_start=((floor-1)//10)*10+1,
                     batch_end=min(100,((floor-1)//10+1)*10),current_floor=floor,updated=time.time(),
                     phase='result' if s!='tower_battle' else 'battle')
            if s!='tower_battle':t.setdefault('cleared',{})[mode]=floor
        elif s=='tower_preparation' and (t.get('needs_reconcile') or (t.get('phase')=='result' and not t.get('batch_end'))):
            t.update(inflight=False,verified_mode=mode,mode=mode,current_floor=floor,phase='enter')
        else:return
        t.pop('needs_reconcile',None);t.pop('suspended_by',None)
        t['reward_attempts']={};self.last_progress=now;self.unknown_since=None;self.save()
        w.expected=None
        w.history.append((time.time(),f'현재 화면 동기화: 시험의탑 {mode} {floor}층'))

    def cancel(self):
        self.w.pause('user_pause')
        self.task['enabled']=False;self.task['phase']='cancelled';self.save()
        if self.request:
            cid,callback=self.request;self.request=None
            callback(cid,'cancelled',self.w.name+': 시험의탑 관리 중지 · 게임 전투는 유지')

    def stop_at_home(self):
        self.task.pop('entry_pending',None)
        self.task['stop_requested']=True;self.save()

    def bootstrap_done(self,cid,status,detail):
        if status=='succeeded':
            self.task['phase']='enter';self.task['background_ready']=True;self.save()
        else:self.w.pause('tower_background_setup_failed')

    def reward_tap(self,o,name,xy,now):
        key=o.state+':'+str(self.task.get('batch_end'))
        retries=self.task.setdefault('reward_attempts',{})
        count=retries.get(key,0)
        if count and now-self.last_progress<5:return False
        if count>=3:
            self.w.pause('tower_reward_unverified');return False
        if self.tap(o,name,xy,now):
            retries[key]=count+1;self.last_progress=now;self.save();return True
        return False

    def normal_completion_offer(self,o):
        """A verified post-Normal-100 offer exits to home, including both-mode jobs."""
        if (not self.active or o.state!='dungeon_promotion' or not o.facts.get('trial_offer')
                or not o.facts.get('close_verified') or self.task.get('cleared',{}).get('normal')!=100
                or not (self.task.get('normal_offer_pending') or
                        self.task.get('mode')=='normal' and self.task.get('current_floor')==100)):
            return
        self.task.update(return_home_after_normal_offer=True,phase='return',inflight=False,
                         verified_mode=None,needs_reconcile=False)
        self.task.pop('service',None);self.task.pop('service_open_attempts',None)
        self.task.pop('normal_offer_pending',None)
        self.save()

    def completed(self):
        self.task['enabled']=False;self.task['phase']='completed';self.save()
        self.w.history.append((time.time(),'시험의탑 목표 층 완료 · 던전 복귀 확인'))
        if self.request:
            cid,callback=self.request;self.request=None
            detail=('시험의탑 노말 100층 완료 · 광고 정리 · 메인 화면 복귀 확인'
                    if self.task.get('return_home_after_normal_offer') else '시험의탑 목표 100층 완료 및 던전 복귀 확인')
            callback(cid,'succeeded',self.w.name+': '+detail)

    def tap(self,o,name,xy,now):
        if not xy:return False
        return self.w.arena_cycle.tap(o,name,xy,now)

    def tick(self,o,now):
        if not self.active:return False
        w=self.w;t=self.task;s=o.state;f=o.facts
        if s!='tower_defeat_wait':self.defeat_wait_since=None
        if s!='tower_map':self.map_no_ready_since=None
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
        if t.get('entry_pending'):
            # An explicit Trial entry supersedes an older automatic home route.
            if w.activity.active and w.activity.task.get('dimension_auto'):
                w.activity.task['enabled']=False;w.activity.save()
            if w.activity.active and w.activity.task.get('goal','').startswith('tower:'):
                target=w.activity.task['goal'].rsplit(':',1)[1]
                if target in {'normal','hard','both'}:
                    # t.get('mode','normal') kept a stored None (TypeError on the mode screen).
                    t.update(target=target,mode=target if target!='both' else (t.get('mode') or 'normal'))
                    w.activity.task['enabled']=False;w.activity.save()
            if not w.activity.active:t.pop('stop_requested',None)
            if s in {'dungeon_home','dungeon_map','dungeon_world','dungeon_list','dungeon_return'} and not w.operation and not w.store.unresolved(w.id):
                # The completed result is already closed. A stale settling owner
                # must not block home or let automatic dungeon entry take over.
                t.pop('service',None);t.pop('service_sale_verified',None)
                t.update(phase='enter',inflight=False,needs_reconcile=True)
                if w.remote_ticket and (w.remote_ticket.get('initial') or w.remote_ticket.get('home_only')):
                    w.finish_remote('cancelled',w.name+': 명시적 시탑 입장 우선')
                w.expected=None;self.save()
                if s in {'dungeon_list','dungeon_return'}:
                    p=w.rec.profile;action='close_map_list' if s=='dungeon_list' else f.get('action')
                    if action and action in p.get('actions',{}):
                        self.tap(o,action,[p['actions'][action][i]*SIZE[i]/p['size'][i] for i in range(2)],now)
                    return True
            if s in {'running','finished','sold','sell_select','sell_confirm','sale_warning','restart','dungeon_restart'}:
                t.update(inflight=False,verified_mode=None,current_floor=None,phase='enter')
                t['service']='folding' if s in {'running','restart','dungeon_restart'} else 'settling'
                self.save()
                if s in {'restart','dungeon_restart'}:
                    p=w.rec.profile
                    self.tap(o,'tower_cancel_preparation',[p['actions']['cancel_preparation'][i]*SIZE[i]/p['size'][i] for i in range(2)],now)
                    return True
            elif s in {'tower_map','tower_preparation','tower_battle','tower_result','tower_chest','tower_summary'}:
                t.pop('entry_pending',None);self.save()
        if (t.get('return_home_after_normal_offer') and s in {'running','finished','sold'}
                and not w.operation and not w.store.unresolved(w.id)):
            self.tap(o,'tower_fold_dungeon',[934,79],now)
            return True
        if t.get('return_home_after_normal_offer') and s in {'restart','dungeon_restart'}:
            p=w.rec.profile
            self.tap(o,'tower_cancel_preparation',[p['actions']['cancel_preparation'][i]*SIZE[i]/p['size'][i] for i in range(2)],now)
            return True
        dimension=getattr(getattr(w,'dimension_cycle',None),'task',{})
        if (t.get('service') and dimension.get('sale_verified') and dimension.get('phase') in {'exit_route','exited'}
                and s in {'dungeon_home','dungeon_map','dungeon_world'} and not w.operation and not w.store.unresolved(w.id)):
            t.pop('service',None);t.pop('service_open_attempts',None);t['needs_reconcile']=True
            self.last_progress=now;self.save()
        if s=='tower_loot' and f.get('reward_info_verified') and not w.operation and not w.store.unresolved(w.id):
            if t.get('service')=='opening':
                t.pop('service',None);t.pop('service_open_attempts',None);self.save()
            self.reward_tap(o,'tower_close_reward_info',f.get('confirm_xy'),now)
            return True
        if f.get('energy_shortage') and s in {'tower_result','tower_chest','tower_summary'}:
            t['energy_detour']=True
            if t.get('service')=='opening' and not w.operation and not w.store.unresolved(w.id):t.pop('service',None)
            self.save()
        if s=='dimension_running' and t.get('background_dimension'):
            if not w.operation and not w.store.unresolved(w.id):
                if self.tap(o,'tower_fold_dimension',[934,81],now):w.expected=None
            return True
        if s=='dungeon_energy_notice' and time.time()<t.get('energy_wait_until',0):
            if f.get('arena_xy') and not w.operation and not w.store.unresolved(w.id):
                self.tap(o,'tower_close_energy_notice',f['arena_xy'],now)
            return True
        if s=='dungeon_energy_notice' and f.get('charge_shop_xy'):
            t['energy_detour']=True;t['needs_reconcile']=True;self.save()
            self.tap(o,'tower_open_charge_shop',f['charge_shop_xy'],now)
            return True
        if s in {'tower_defeat_result','tower_defeat_wait'}:
            if not f.get('defeat_verified') or w.operation or w.store.unresolved(w.id):return True
            if t.get('phase')!='retry':
                # 2026-12-09 20:38 훈익 64층: the 3-tap limit for the DEFEATED screen was counted per
                # 10-floor batch, so the 4th defeat of one batch paused (tower_reward_unverified).
                # Each new defeat (coming from battle) gets its own 3 taps.
                t.setdefault('reward_attempts',{}).pop('tower_defeat_result:'+str(t.get('batch_end')),None)
            t.update(phase='retry',needs_reconcile=True,retry_pending=True,inflight=False)
            self.save()
            if s=='tower_defeat_result':
                self.unknown_since=None
                self.reward_tap(o,'tower_advance_defeat',f.get('continue_xy'),now)
            else:
                # 2026-12-16 09:34 옥절 하드 60층: a 2.5-minute boss fight showed unknown frames (no floor label) after
                # the last battle frame; the shared unknown clock then paused on the FIRST DEFEATED frame. The
                # DEFEATED animation gets its own 120 s clock that starts when it is first seen.
                self.unknown_since=None
                if getattr(self,'defeat_wait_since',None) is None:self.defeat_wait_since=now
                elif now-self.defeat_wait_since>120:w.pause('tower_retry_controls_unverified')
            return True
        if s=='tower_defeat':
            if not f.get('failure_verified') or not f.get('retry_xy'):return True
            if w.operation or w.store.unresolved(w.id):return True
            if now-t.get('failure_last_input',-100)<5:return True
            # A failed attempt is not a retry limit. Only an unchanged retry
            # control with no transition is limited, independently per defeat.
            if t.get('retry_control_attempts',0)>=3:w.pause('tower_retry_unverified');return True
            t.update(phase='retry',needs_reconcile=True,inflight=False,retry_pending=True)
            self.save()
            if self.tap(o,'tower_retry_same_team',f['retry_xy'],now):
                t['failure_clicks']=t.get('failure_clicks',0)+1;t['failure_last_input']=now
                t['retry_control_attempts']=t.get('retry_control_attempts',0)+1
                self.last_progress=now;self.save()
                w.history.append((time.time(),'시탑 패배 확인 · 기존 편성으로 현재 층부터 자동진행 재시도'))
            return True
        actual_arena=s in {'arena_choice','arena_lobby','arena_rivals','arena_preparation','arena_battle','arena_battle_off','arena_victory','arena_rival_result','arena_rival_popup','arena_rival_confirm','arena_notice'}
        if actual_arena:
            if t.get('suspended_by')!='arena':
                t['suspended_by']='arena';self.save()
                if not w.operation and not w.store.unresolved(w.id):w.expected=None
            return False
        if t.get('suspended_by')=='arena':
            if w.arena_cycle.phase or w.arena_cycle.request or w.remote_ticket:return False
            t.pop('suspended_by',None);self.save()
        if s in {'macro_test','macro_test_suspected','crystal_shortage','battle_failed','tower_defeat'}:
            w.pause('tower_battle_failed' if s in {'tower_defeat','battle_failed'} else s);return True
        if t.get('inflight') and not t.get('service') and s in {'running','finished','sold'}:
            # The user may have opened the background result themselves, or
            # the manager may restart with that overlay visible. Adopt only
            # the observed overlay; keep the existing Trial launch intent.
            t['service']='folding' if s=='running' else 'settling';self.save()
        # Existing financial reconciliation remains the sole owner of a sale.
        if w.operation or w.store.unresolved(w.id):
            return s not in {'finished','sold','sell_select','sell_confirm','sale_warning','purchase_done','purchase_confirm','shop'}
        if s in {'energy_required','charge_method','shop','purchase_confirm','purchase_done'}:
            t['energy_detour']=True;self.save()
            return False # Existing ledger and resource consensus authorize charging.
        if s=='tower_pause':
            if t.get('fold_resume_attempts',0)>=3:
                w.pause('tower_pause_resume_unverified');return True
            if now-self.last_progress<3:return True
            if self.tap(o,'tower_resume_after_fold',[500,247],now):
                t['fold_resume_attempts']=t.get('fold_resume_attempts',0)+1
                self.last_progress=now;self.save()
            return True
        if t.get('phase')=='bootstrap' and not t.get('stop_requested'):
            if not w.remote_ticket:
                w.rec.validate_live(w.account.get('sale_conditions_confirmed'),False)
                from .dungeons import home_dungeon
                target=home_dungeon(w)
                w.remote_ticket={'id':'tower-background-'+w.id,'action':'dungeon:'+target,
                    'phase':'requested','expires':now+3600,'callback':self.bootstrap_done}
                w.store.flag(w.id,'dungeon_change_pending',target);w.expected=None
            return False
        # A background dungeon uses the existing audited sale/recharge engine.
        # Its overlay is a detour: never replace the Trial mode, floor or intent.
        if t.get('service'):
            if ((s.startswith('tower_') or s in {'dungeon_home','dungeon_map','dungeon_world'}) and t['service']=='folding') or (s.startswith('tower_') and not f.get('repeat_complete_xy') and now-self.last_progress>=10):
                t.pop('service',None);t.pop('service_sale_verified',None);self.last_progress=now;self.save()
            elif s=='running':
                t['service']='folding';self.save()
                if self.tap(o,'tower_fold_dungeon',[934,81],now):w.expected=None
                return True
            elif s in {'finished','sold','restart','dungeon_restart','battle_continue_confirm','sell_select','sell_confirm','sale_warning','energy_required','charge_method','shop','purchase_confirm','purchase_done'}:
                if s in {'finished','sold'} and w.expected=={'finished_no_sale'}:t['service_sale_verified']=True
                if (t.get('stop_requested') or t.get('entry_pending')) and t.get('service_sale_verified') and s in {'finished','sold'}:
                    if self.tap(o,'tower_fold_dungeon',[934,79],now):
                        w.expected=None;t['service']='folding';self.save()
                    return True
                t['service']='settling';self.save();return False
            elif s.startswith('tower_') or s=='battle_repeat_complete':
                # The icon may not have opened yet; reobserve, never double tap.
                if t['service']=='opening' and s.startswith('tower_') and not f.get('repeat_complete_xy') and now-self.last_progress>=10:
                    t.pop('service',None);t.pop('service_open_attempts',None)
                    self.last_progress=now;self.save();return True
                if t['service']=='opening' and f.get('repeat_complete_xy') and now-self.last_progress>=10 and t.get('service_open_attempts',1)<3:
                    if self.tap(o,'tower_open_completed_dungeon',f['repeat_complete_xy'],now):
                        t['service_open_attempts']=t.get('service_open_attempts',1)+1
                        self.last_progress=now;self.save()
                    return True
                if now-self.last_progress>30:w.pause('tower_background_open_unverified')
                return True
            else:
                if now-self.last_progress>180:w.pause('tower_background_return_unverified')
                return True
        if s in {'tower_battle','tower_result','tower_chest','tower_summary','battle_repeat_complete'} and t.get('inflight') and not t.get('stop_requested') and not t.get('energy_detour') and f.get('repeat_complete_xy'):
            t['service']='opening';self.save()
            if not self.tap(o,'tower_open_completed_dungeon',f['repeat_complete_xy'],now):
                t.pop('service',None);self.save()
            else:
                t['service_open_attempts']=1;self.last_progress=now;self.save()
            return True
        if s in {'tower_result','tower_chest','tower_summary'}:
            if s=='tower_result' and f.get('result_verified') and type(f.get('cleared_floor')) is not int:
                if self.unknown_since is None:self.unknown_since=now
                if now-self.unknown_since>=5:
                    t.update(phase='result',inflight=True,needs_reconcile=True)
                    self.save();self.reward_tap(o,'tower_collect_result',f.get('continue_xy'),now)
                return True
            if s=='tower_chest' and f.get('chest_verified') and (type(f.get('cleared_floor')) is not int or f.get('mode')!=t.get('mode')):
                t.update(phase='result',inflight=True,needs_reconcile=True)
                self.save();self.reward_tap(o,'tower_open_chest',[496,340],now)
                return True
            if type(f.get('cleared_floor')) is not int or f.get('mode')!=t['mode']:
                if f.get('trial_title_verified') and f.get('mode')==t['mode'] and t.get('inflight'):
                    # An unreadable digit is not a reason to strand a verified
                    # reward flow. Never label it cleared: the next actual prep
                    # must reconcile the batch boundary before another launch.
                    if self.unknown_since is None:self.unknown_since=now
                    if s=='tower_chest':
                        t['phase']='result';self.reward_tap(o,'tower_open_chest',[496,340],now);return True
                    if s=='tower_summary' and f.get('next_available') and not t.get('stop_requested'):
                        self.reward_tap(o,'tower_next_floor',[319,305],now);return True
                    if s=='tower_summary' and t.get('stop_requested'):
                        if self.tap(o,'tower_finish_mode',[682,305],now):t['inflight']=False;t['phase']='home';self.save()
                        return True
                    if s=='tower_result' and now-self.unknown_since>=5:
                        t['phase']='result';self.reward_tap(o,'tower_collect_result',f.get('continue_xy'),now);return True
                if self.unknown_since is None:self.unknown_since=now
                elif now-self.unknown_since>120:w.pause('tower_result_unverified')
                return True
            self.unknown_since=None
        if t.get('phase')=='return' and s in {'running','finished','sold'}:
            self.completed();return False
        if t.get('phase')=='return' and s in {'dungeon_world','dungeon_list','dungeon_return','restart','dungeon_restart'} and not t.get('return_home_after_normal_offer'):return False
        if s=='tower_battle':
            if t.get('needs_reconcile') and not t.get('inflight'):
                # Explicitly taking over a user-started battle: wait for a
                # stable screen/result instead of rejecting its first frame.
                t['inflight']=True;t['phase']='adopt_mode';self.save()
            t.pop('retry_control_attempts',None)
            if f.get('auto_off') and t.get('inflight'):
                self.tap(o,'tower_enable_auto',[185,525],now)
                return True
            t.pop('fold_resume_attempts',None)
            if any(key in t for key in ('failure_clicks','failure_last_input','retry_pending')):
                t.pop('failure_clicks',None);t.pop('failure_last_input',None);t.pop('retry_pending',None);self.save()
            if not t.get('inflight'):
                # Let reconcile observe the second stable combat frame before
                # treating a stale saved launch cursor as an untracked battle.
                if w.streak<w.cfg.get('stable_frames',2):return True
                w.pause('tower_untracked_battle');return True
            t['phase']='battle'
            # 2026-12-14 16:42 칸다소바 하드 74층: a 9-minute boss fight alternated battle frames with unknown ones (skill
            # name banners); the unknown clock was never reset by a battle frame and paused after 180 s.
            self.unknown_since=None
            floor=f.get('floor')
            if type(floor) is int and t.get('batch_start',101)<=floor<=t.get('batch_end',0) and floor!=t.get('current_floor'):
                t['current_floor']=floor;t['updated']=time.time();self.save()
                self.last_progress=now
            self.unknown_since=None
            return True
        if t.get('inflight') and now-self.last_progress>2700:
            w.pause('tower_batch_timeout');return True
        if s=='tower_preparation':
            t.pop('retry_control_attempts',None)
            self.unknown_since=None
            floor=f.get('floor')
            if t.get('stop_requested') or t.get('phase')=='return' or t.get('mode') not in {'normal','hard'} or t.get('verified_mode')!=t['mode']:
                self.tap(o,'tower_cancel_preparation',[972,20],now);return True
            if type(floor) is not int or not 1<=floor<=100 or f.get('team_count')!=5:
                if now-self.last_progress>120:w.pause('tower_preparation_unverified')
                return True
            if t.get('energy_wait_until'):
                if time.time()<t['energy_wait_until']:
                    self.last_progress=now;return True   # natural energy; no start input until then
                t.pop('energy_wait_until',None);self.save()
            if t.get('inflight'):
                if floor==t.get('batch_end',0)+1:
                    t['cleared'][t['mode']]=t['batch_end'];t['inflight']=False;t['reward_stage']=None;t['loot_collected']=False;self.save()
                else:
                    if floor==t.get('batch_start') and now-self.last_progress>30:
                        w.pause('tower_start_unverified')
                    elif now-self.last_progress>30:
                        w.pause('tower_progress_unverified')
                    return True
            t['current_floor']=floor
            # Floor numbers come from two independent original/normalized reads.
            # A new target is policy; successful completion is never calculated.
            end=min(100,((floor-1)//10+1)*10)
            final_retry=bool(f.get('single_start_verified') and floor%10==0 and
                (t.get('retry_pending') or t.get('energy_detour') or f.get('interrupted_auto')))
            if not f.get('auto_progress') and not final_retry:return True
            if final_retry and f.get('interrupted_auto'):end=floor
            old=dict(t);t.update(inflight=True,batch_start=floor,batch_end=end,phase='launching',updated=time.time())
            self.save()  # Intent precedes the mouse DOWN.
            try:
                action=('tower_start_final_retry' if floor==100 else 'tower_start_boundary') if final_retry else 'tower_start_batch'
                sent=self.tap(o,action,[869,398] if final_retry else [869,502],now)
            except Exception as exc:
                from .engine import WindowsInputError
                if isinstance(exc,WindowsInputError) and str(exc) in {
                    'windows_user_active','windows_focus_changed','windows_geometry_changed',
                    'windows_window_obscured','windows_frame_expired','windows_fresh_capture_required','windows_emergency_stop'}:
                    self.task=old;self.save()
                raise
            if not sent:self.task=old;self.save()
            else:
                self.last_progress=now
                t.pop('energy_detour',None);self.save()
            return True
        if s in {'tower_result','tower_chest'}:
            if not t.get('inflight'):return True
            cleared=f.get('cleared_floor')
            if f.get('mode')!=t['mode'] or type(cleared) is not int:return True
            if not t['batch_start']<=cleared<=t['batch_end']:return True
            if cleared>t['cleared'].get(t['mode'],0):
                t['cleared'][t['mode']]=cleared;t['current_floor']=cleared
                t['updated']=time.time()
                self.last_progress=now;self.save()
            if f.get('energy_shortage'):
                t.update(energy_detour=True,interrupted_floor=cleared,needs_reconcile=True)
                self.save()
            if cleared!=t['batch_end'] and not f.get('energy_shortage'):return True  # Intermediate wins normally advance themselves.
            t['cleared'][t['mode']]=cleared;t['phase']='result';self.save()
            if cleared==100:self.snapshot(t['mode']+'-100')
            # Each observed reward stage is handled once; UI transitions and
            # reopenings are reobserved without starting another battle.
            stage=s+':'+str(cleared)
            xy=[496,340] if s=='tower_chest' else f.get('continue_xy')
            if self.reward_tap(o,'tower_open_chest' if s=='tower_chest' else 'tower_collect_result',xy,now):
                t['reward_stage']=stage;self.last_progress=now;self.save()
            return True
        if s=='tower_summary':
            cleared=f.get('cleared_floor')
            if f.get('mode')!=t['mode'] or cleared not in {t.get('batch_end'),t.get('interrupted_floor')}:return True
            if not t.get('inflight'):return True
            t['cleared'][t['mode']]=cleared;self.save()
            if t.get('stop_requested'):
                if self.tap(o,'tower_finish_mode',[682,305],now):
                    t['inflight']=False;t['phase']='home';self.save()
                return True
            if cleared==100:self.snapshot(t['mode']+'-100')
            if cleared==100:
                if t['mode']=='normal':t['normal_offer_pending']=True
                if self.tap(o,'tower_finish_mode',[682,305],now):
                    t['inflight']=False;t['verified_mode']=None
                    if t['target']=='both' and t['mode']=='normal':
                        t['mode']='hard';t['phase']='enter';t['current_floor']=None
                    else:t['phase']='return'
                    self.last_progress=now;self.save()
            else:
                self.reward_tap(o,'tower_next_floor',[319,305],now)
            return True
        if s=='tower_loot':
            if f.get('reward_info_verified'):
                self.reward_tap(o,'tower_close_reward_info',f.get('confirm_xy'),now)
                return True
            if t.get('retry_pending'):
                self.reward_tap(o,'tower_confirm_defeat_loot',[500,453],now)
                return True
            if t.get('phase')!='result' or not t.get('inflight'):return True
            if self.reward_tap(o,'tower_confirm_loot',f.get('confirm_xy',[500,453]),now):
                t['loot_collected']=True;self.last_progress=now;self.save()
            return True
        if s=='tower_map':
            self.unknown_since=None
            mode=f.get('mode')
            if mode in {'normal','hard'} and not f.get('ready_xy') and (f.get('mode_complete') or t.get('cleared',{}).get(mode)==100):
                # A completed map is independent proof after the final loot
                # closes directly to the map, including after a restart.
                t.setdefault('cleared',{})[mode]=100
                t['inflight']=False;t['verified_mode']=None
                if t.get('return_home_after_normal_offer'):t['phase']='return'
                elif t.get('stop_requested'):t['phase']='home'
                elif mode=='normal' and t.get('target')=='both':
                    t['mode']='hard';t['phase']='enter';t['current_floor']=None
                elif mode==t.get('mode'):t['phase']='return'
                self.last_progress=now;self.save()
            if t.get('cleared',{}).get(mode)==100:self.snapshot(mode+'-map')
            if t.get('stop_requested') or t.get('phase')=='return':
                self.tap(o,'tower_close_map',[878,58],now);return True
            if mode!=t['mode']:
                self.tap(o,'tower_open_modes',[182,510],now);return True
            t['verified_mode']=mode;self.seen_map=mode
            floor=f.get('floor')
            if f.get('ready_xy'):
                # Click verified READY even when its small number is unreadable;
                # the preparation title independently verifies 1..100 before start.
                t.update(inflight=False,phase='enter',needs_reconcile=False)
                t.pop('normal_offer_pending',None)
                if type(floor) is int and 1<=floor<=100:
                    t['current_floor']=floor
                    if t.get('cleared',{}).get(mode,0)>=floor:t['cleared'][mode]=floor-1
                self.map_no_ready_since=None
                self.save();self.tap(o,'tower_select_floor',f['ready_xy'],now);return True
            # 2026-12-16 11:57 옥절 하드 60층: 보스층 READY(붉은 투구 아이콘 아래)를 못 읽어 지도에서 말없이 대기했다.
            # READY 없는 지도가 90초 이어지면 화면을 남기고 정지해 알린다(완료 지도·복귀·모드 전환은 위에서 처리). 설계 08.
            if getattr(self,'map_no_ready_since',None) is None:self.map_no_ready_since=now
            elif now-self.map_no_ready_since>90:
                self.map_no_ready_since=None;w.pause('tower_ready_unverified');return True
            if type(floor) is not int:return True
            if t.get('inflight'):
                if floor==t.get('batch_end',0)+1:
                    t['cleared'][mode]=t['batch_end'];t['inflight']=False;t['phase']='enter'
                elif floor==t.get('batch_start'):
                    w.pause('tower_start_unverified');return True
                else:w.pause('tower_progress_unverified');return True
            t['current_floor']=floor;self.save()
            self.tap(o,'tower_select_floor',f.get('ready_xy'),now);return True
        if s=='tower_modes':
            if t.get('stop_requested') or t.get('phase')=='return' or t.get('mode') not in {'normal','hard'}:
                # Leaving: never choose a mode for a stopped (or modeless) task.
                self.tap(o,'tower_close_map',[878,58],now);return True
            self.tap(o,'tower_choose_'+t['mode'],[336,340 if t['mode']=='normal' else 408],now);return True
        if s=='tower_choice':
            self.tap(o,'tower_choose_trial',[343,280],now);return True
        if s=='dungeon_promotion':
            if f.get('close_verified'):
                self.normal_completion_offer(o)
                self.tap(o,'close_promotion',f.get('close_xy',[974,65]),now)
            return True
        if s=='arena_notice' and t.get('inflight'):
            key='close_xy' if f.get('today_checked') else 'today_xy'
            self.tap(o,'tower_notice_close' if f.get('today_checked') else 'tower_notice_today',f.get(key),now)
            return True
        if t.get('stop_requested') and not self.request and s in {'dungeon_map','dungeon_world'} and not t.get('inflight'):
            # A stop with no requester ends outside the Tower; never walk back in.
            t['enabled']=False;t['phase']='cancelled';self.save();return False
        if s=='dungeon_map':
            if t.get('stop_requested') or t.get('phase')=='return':
                self.tap(o,'return_home_map',f.get('tower_back_xy'),now)
            else:
                # The icon is located from its registered label, not a world-map coordinate.
                self.tap(o,'tower_open_trial',f.get('tower_xy'),now)
            return True
        if s=='dungeon_world':
            if self.tap(o,'close_repeat_world',[934,79],now):w.expected=None
            return True
        if s=='dungeon_home':
            if t.get('stop_requested'):
                t['enabled']=False;t['phase']='cancelled';self.save()
                if self.request:
                    cid,callback=self.request;self.request=None
                    callback(cid,'cancelled',w.name+': 시험의탑 종료 · 메인 화면 복귀 확인')
                return True
            if t.get('phase')=='return':
                # Release the Trial owner at the actual home screen so it
                # cannot keep blocking Arena/Dragon management after Hard 100.
                self.completed()
                if t.get('return_home_after_normal_offer'):return True
                if not w.activity.active and not w.remote_ticket:
                    from .dungeons import home_dungeon
                    w.start_remote('tower-return-'+w.id,'dungeon:'+home_dungeon(w),lambda *args:None)
                return True
            if f.get('menu')!='basic':
                if f.get('deselect_xy'):self.tap(o,'arena_deselect',f['deselect_xy'],now)
                elif now-self.last_progress>120:w.pause('home_menu_recovery_failed')
            else:self.tap(o,'tower_open_world',[563,508],now)
            return True
        if s=='running' and not t.get('inflight'):
            self.tap(o,'tower_fold_dungeon',[934,81],now);w.expected=None;return True
        if s in {'finished','sold'} and not t.get('inflight'):
            if w.last_action=='cancel_sell' and w.expected=={'finished_no_sale'}:
                if self.tap(o,'tower_close_dungeon',[934,79],now):w.expected=None
                return True
            return False  # Existing selected-sale verification handles the rewards.
        if s in {'sell_select','sell_confirm','sale_warning'}:return False
        if s=='restart' and not t.get('inflight'):
            xy=w.rec.profile['actions']['cancel_preparation'];base=w.rec.profile['size']
            self.tap(o,'cancel_preparation',[xy[i]*SIZE[i]/base[i] for i in range(2)],now);w.expected=None
            return True
        if t.get('inflight'):
            if self.unknown_since is None:self.unknown_since=now
            elif now-self.unknown_since>180:w.pause('tower_unknown_screen')
            return True  # Transient boss/skill/entry animations never trigger a click.
        if self.unknown_since is None:self.unknown_since=now
        elif now-self.unknown_since>120:w.pause('tower_unknown_screen')
        return True
