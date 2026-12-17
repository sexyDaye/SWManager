"""Independent eight-hour exploration. Its purchase is IV/500/150, never III/300/90."""
import json
import logging
import time
import uuid
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from .numeric import read_number,read_energy
from .dungeons import SUPPORTED_DUNGEONS
from . import crystal_policy

SIZE=(1000,562)
MIN_RECHARGE_BALANCE=150  # 2026-11-13 user: no reserve; only the actual IV price.
LOG=logging.getLogger('swmanager')
# Managed exploration targets (account / identity `exploration.target`). 2026-12-14 user "카이로스던전 용의던전
# 8시간으로 해주면돼": 칸다소바 has 이계 던전·이계 레이드 locked, so its exploration is Kairos 용의 던전 8 hours.
TARGETS={'chaos5':'이계 레이드 5단계','kairos_dragon8':'카이로스 용의 던전'}

def target_of(account):return ((account or {}).get('exploration') or {}).get('target')

def managed(account):
    """True when the bot keeps this account's 8-hour exploration running (raid 5 or Kairos dragon)."""
    return target_of(account) in TARGETS

class ExplorationVision:
    def __init__(self,directory,bank,energy_bank):
        self.root=Path(directory)/'templates/exploration';self.enabled=False;self.raid_target=False;self.resource_probe=False
        p=self.root/'rules.json';self.rules=json.loads(p.read_text()) if p.exists() else {}
        self.images={p.name:np.asarray(Image.open(p).convert('RGB'),dtype=np.float32) for p in self.root.glob('*.png')}
        self.bank,self.energy_bank=bank,energy_bank
        from .tower_text import TowerText
        self.text=TowerText();self.running_job=None;self.running_job_at=0
        self.running_result={};self.running_result_at=0

    def hit(self,im,name,box,threshold=.973):
        if name not in self.images:return False
        x1,y1,x2,y2=box;t=self.images[name];h,w=t.shape[:2]
        a=np.asarray(im.crop((x1-3,y1-3,x2+3,y2+3)),dtype=np.float32)
        if a.shape[0]<h or a.shape[1]<w:return False
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF));a=a[y:y+h,x:x+w]
        score=1-float(abs(a-t).mean())/255
        if threshold-.03<=score<threshold:
            score=max(score,1-float(abs(cv2.GaussianBlur(a,(3,3),0)-cv2.GaussianBlur(t,(3,3),0)).mean())/255)
        return score>=threshold

    def find(self,im,name,box,threshold=.96):
        """Centre of the best match of `name` anywhere inside `box` (a list may scroll), else None."""
        if name not in self.images:return None
        t=self.images[name];h,w=t.shape[:2];x1,y1,x2,y2=box
        a=np.asarray(im.crop(box),dtype=np.float32)
        if a.shape[0]<h or a.shape[1]<w:return None
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
        if 1-float(abs(a[y:y+h,x:x+w]-t).mean())/255<threshold:return None
        return [x1+x+w//2,y1+y+h//2]

    def number(self,raw,im,box,ratio=False):
        reader=read_energy if ratio else read_number;bank=self.energy_bank
        vals=[]
        for source,b in ((im,box),(raw,[round(v*raw.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])):
            crop=source.crop(b);v=[reader(crop,bank,f) for f in (.5,.6,.7,.8,.9,.95)]
            v=[n for n in v if n is not None]
            if len(v)<2 or len(set(v))!=1:return None
            vals.append(v[0])
        return vals[0] if vals[0]==vals[1] else None

    def exact_label(self,im,source,box):
        """Every numeric component must match; background cannot hide a wrong digit."""
        def parts(a):
            white=source=='shop' and box[1]==317
            mask=((a[...,0]>180)&(a[...,1]>155)&(a[...,2]>90)&
                  ((a[...,0]-a[...,1])<65)).astype('uint8')
            if white:mask=((a[...,0]>210)&(a[...,1]>180)&(a[...,2]>150)&((a[...,0]-a[...,1])<45)).astype('uint8')
            _,_,stats,_=cv2.connectedComponentsWithStats(mask)
            return [cv2.resize(mask[y:y+h,x:x+w],(24,32),interpolation=cv2.INTER_NEAREST).astype(bool)
                    for x,y,w,h,area in sorted(stats[1:],key=lambda row:row[0]) if h>=8 and area>=8]
        x1,y1,x2,y2=box
        actual=parts(np.asarray(im.crop(box),dtype=np.float32))
        references=[self.images[source+'.png']]+[a for name,a in self.images.items() if name.startswith(source+'_native_')]
        for reference in references:
            original=Image.fromarray(reference.astype('uint8'))
            for width in (1000,800,875,937,1002,1182,1280,1920):
                sample=original if width==1000 else original.resize((width,round(width*.562))).resize(SIZE)
                expected=parts(np.asarray(sample.crop(box),dtype=np.float32))
                if expected and len(expected)==len(actual) and all(
                        np.logical_and(a,b).sum()/max(1,np.logical_or(a,b).sum())>=.88
                        for a,b in zip(actual,expected)):return True
        return False

    def mark(self,im,name):
        if name=='sold_mark':
            clean=self.images.get('sold_mark_clean_20261019.png')
            if clean is not None:
                mask=lambda a:((a[...,1]>115)&(a[...,0]<190)&(a[...,2]<140)).astype(np.float32)
                a=mask(np.asarray(im.crop((130,120,868,461)),dtype=np.float32))
                for scale in (.95,1,1.05):
                    t=mask(cv2.resize(clean,None,fx=scale,fy=scale));h,w=t.shape
                    _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
                    actual=a[y:y+h,x:x+w]
                    if np.logical_and(actual,t).sum()/max(1,np.logical_or(actual,t).sum())>=.75:return True
        t=self.images.get(name+'.png')
        if t is None:return False
        mask=(lambda a:(a[...,0]>180)&(a[...,1]>200)&(a[...,2]<120)) if name=='tick' else (lambda a:(a[...,1]>115)&(a[...,0]<190)&(a[...,2]<140))
        t=mask(t).astype(np.float32);a=mask(np.asarray(im.crop((130,120,868,461)),dtype=np.float32)).astype(np.float32)
        if t.sum()<20:return False
        h,w=t.shape;_,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
        actual=a[y:y+h,x:x+w]
        return bool(np.logical_and(actual,t).sum()/max(1,np.logical_or(actual,t).sum())>=.75)

    def facts(self,raw,im):
        if self.enabled:
            native=self.current_layout(im)
            if native:return native
        if self.enabled and self.raid_target and not self.hit(im,'preparation_1.png',[541,189,826,234]) and self.hit(im, 'preparation_2.png', [438,297,642,332]) and self.hit(
                im, 'scout_start_label.png', [605,470,698,499], .96):
            target = self.text.facts(raw, im, (460,177,875,239), 'scout_chaos_five')
            if target:
                duration = self.text.facts(raw, im, (737,345,864,388), 'scout_eight_cost')
                if duration:
                    return {'state':'exploration_preparation', 'xy':[652,483],
                            'eight_xy':[800,394], 'eight_selected':self.hit(
                                im,'scout_eight_check.png',[737,337,770,367],.96),
                            **target, **duration}
            return {'state':'exploration_raid_check', **target}
        for key,rule in self.rules.items():
            if rule.get('private') and not self.enabled and key!='purchase':continue
            # 2026-12-17 09:39 account1: the reservation box label became '7일간 다시 보지 않기' (design 06 12-15 22:38),
            # so the old label anchor never matched and the start paused; an anchor may list alternatives.
            if not all(any(self.hit(im,x['file'],x['roi'],x['threshold']) for x in [a,*a.get('alternatives',())])
                       for a in rule['anchors']):continue
            if key=='purchase' and not self.exact_label(im,'purchase',[369,202,415,233]):continue
            if key=='shop' and not (self.exact_label(im,'shop',[808,378,875,410]) and
                                    self.exact_label(im,'shop',[815,317,859,333])):continue
            f={'state':rule.get('state','exploration_'+key),'xy':rule['xy']}
            if key=='running_reserved_20261116':f['repeat_paused']=True
            if key=='reservation':
                from .battle_continue import remember_facts
                f.update(confirmed=True,cancel_xy=[587,373],**remember_facts(raw,self.root.parent.parent))
            if key=='purchase' and not self.enabled:
                return {'state':'exploration_unowned_purchase','xy':[586,344]}
            if key in {'shop','purchase','wrong_purchase'}:
                for name,box,ratio in (('energy',[354,454,441,482],True),('balance',[864,454,945,475],False)):
                    n=self.number(raw,im,box,ratio)
                    if n is not None:f[name]=n
            if key=='shop':f.update(product='IV',gain=500,price=150)
            if key=='purchase':f.update(price=150,gain=500,product='IV')
            if key=='wrong_purchase':f.update(price=90)
            if key=='result_open':
                if self.hit(im,'result_choose_dungeon.png',[88,470,178,499],.96):
                    f['choose_dungeon_xy']=[134,487]
                # User 2026-11-11: runs end at different times (07:54:03, 217 runs);
                # a finished Chaos Beast 5 is always restarted as the 8-hour run.
                # The 8-hour choice and its cost are verified on the next screen.
                if self.hit(im,'chaos_result_new.png',[715,204,881,233],.96):
                    f.update(raid='chaos',difficulty=5,hours=8)
            if key=='lobby':
                if self.hit(im,'raid_lobby_label.png',[767,344,906,375],.96):f['raid_xy']=[826,358]
                # 2026-12-14 칸다소바 09:33 lobby: the bright '카이로스 던전' row (the only unlocked one there).
                if self.hit(im,'kairos_lobby_label_20261214.png',[765,167,900,198],.96):f['kairos_xy']=[832,182]
                if self.hit(im,'lobby_energy_plus.png',[589,119,614,146],.96):f['energy_plus_xy']=[601,133]
            # 'preparation' = Kairos window titled '용의 던전 심연 Hard' (anchor preparation_1). The 8-hour price 500 is
            # inside the eight_selected template, so a selected 8-hour box also proves the price.
            if key=='preparation':f.update(hours=8,cost=500,kairos='dragon',eight_selected=self.hit(im,'eight_selected.png',[726,336,866,438]),eight_xy=[800,394])
            if key=='selection':f['targets']=1 if self.mark(im,'tick') else 0
            if key in {'loot','loot_sold'}:f['sold_verified']=self.mark(im,'sold_mark')
            if key.startswith('result_'):
                value=self.number(raw,im,[513,117,586,146],True)
                if value is not None:f['energy']=value
            return f
        if (self.enabled and self.hit(im,'preparation_0.png',[430,36,582,72])
                and self.hit(im,'preparation_2.png',[438,297,642,332])):
            # 2026-12-14 칸다소바: the Kairos exploration window with another dungeon (or another 용의 던전 floor)
            # shown. The 'preparation' rule above already took the verified 용의 던전 심연 Hard view.
            f={'state':'exploration_kairos','close_xy':[897,52]}
            xy=self.find(im,'kairos_dragon_row_20261214.png',[130,165,375,525])
            if xy:f['dragon_xy']=xy
            return f
        if self.enabled and self.hit(im,'result_closed_0.png',[67,64,208,103]):
            # Previously unseen running layouts may supply telemetry only after
            # independent native/normalized OCR agrees on an active countdown.
            # Animated battle pixels and a changing second must not starve OCR
            # by replacing its cache key on every frame. One bounded job owns
            # both crops from the same instant; current header is checked above.
            from .tower_text import POOL,SLOTS,read
            data=self.running_result if time.monotonic()-self.running_result_at<=25 else {}
            if self.running_job is not None and self.running_job.done():
                try:data=self.running_job.result() or {}
                except Exception:data={}
                if time.monotonic()-self.running_job_at>25:data={}
                self.running_result=data;self.running_result_at=time.monotonic()
                self.running_job=None
            if self.running_job is None and SLOTS.acquire(blocking=False):
                box=(40,60,958,520)
                native=raw.crop([round(v*raw.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])
                crops=[c.resize((c.width*2,c.height*2),Image.Resampling.BICUBIC) for c in (native,im.crop(box))]
                self.running_job_at=time.monotonic();self.running_job=POOL.submit(read,crops,'exploration_running')
                self.running_job.add_done_callback(lambda future:SLOTS.release())
            if data:
                return {'state':'exploration_running',**data,'xy':[933,81]}
        return {}

    def current_layout(self,im):
        # 2026-11-13: cancelling the duration dialog returns to this raid
        # detail, not directly to the scout lobby. Prove the scout backdrop,
        # raid title, start label and close button before exposing either action.
        if all(self.hit(im,n,b,.96) for n,b in (
                ('raid_detail_title_20261113.png',(438,19,561,47)),
                ('raid_detail_close_20261113.png',(849,16,891,55)),
                ('raid_detail_start_20261113.png',(692,440,785,472)),
                ('raid_detail_scout_20261113.png',(76,64,111,91)))):
            facts={'state':'exploration_raid_detail','xy':[742,456],'close_xy':[870,36]}
            if (self.hit(im,'raid_detail_chaos_20261113.png',(163,365,391,392),.96)
                    and self.hit(im,'raid_detail_five_20261113.png',(679,356,801,384),.96)):
                facts.update(raid='chaos',difficulty=5)
            return facts
        if all(self.hit(im,n,b,t) for n,b,t in (
                ('warning_text_new.png',(292,146,707,241),.96),
                ('warning_yes_new.png',(390,355,436,391),.97),
                ('warning_no_new.png',(546,355,634,391),.97))):
            return {'state':'exploration_sale_warning','xy':[413,373]}
        for suffix,boxes,xy,close in (
            ('new',((460,10,548,43),(148,62,210,86),(765,489,869,517),(894,15,929,48)),[818,504],[910,31]),
            ('sold_new',((458,26,550,58),(169,77,229,102),(750,475,850,503),(867,31,900,65)),[800,489],[884,49])):
            if all(self.hit(im,f'loot_{part}_{suffix}.png',box,.96) for part,box in zip(('title','sort','sell','close'),boxes)):
                sold=self.mark(im,'sold_mark')
                return {'state':'exploration_loot_sold' if sold else 'exploration_loot',
                        'xy':xy,'close_xy':close,'sold_verified':sold}
        if all(self.hit(im,n,b,.96) for n,b in (
                ('chaos_duration_new.png',(322,139,682,166)),
                ('chaos_duration_start_new.png',(357,397,464,433)),
                ('chaos_duration_exit_new.png',(559,396,625,433)))) and (
                    (self.hit(im,'chaos_duration_eight_new.png',(627,263,735,292),.96)
                     and self.hit(im,'chaos_duration_cost_new.png',(680,264,732,291),.98))
                    or (self.hit(im,'chaos_duration_eight_unselected_20261113.png',(614,262,731,292),.96)
                        and self.hit(im,'chaos_duration_cost_unselected_20261113.png',(682,264,730,291),.98))):
            return {'state':'exploration_duration','hours':8,'cost':450,'xy':[410,416],
                    'eight_xy':[672,303],'close_xy':[591,416],
                    'eight_selected':self.hit(im,'chaos_duration_check_new.png',(588,245,629,282),.96)}
        if all(self.hit(im,n,b,.96) for n,b in (
                ('running_eight_native.png',(51,129,148,151)),
                ('running_title_native.png',(246,394,421,422)),
                ('running_status_native.png',(718,168,880,199)),
                ('running_timer_label_native.png',(659,274,782,297)),
                ('running_fold_native.png',(917,60,954,98)))):
            return {'state':'exploration_running','xy':[934,80]}
        if all(self.hit(im,n,b,.96) for n,b in (
                ('chaos_running_status_new.png',(719,167,880,200)),
                ('chaos_running_title_new.png',(250,399,421,425)),
                ('chaos_running_footer_new.png',(662,438,945,484)))):
            return {'state':'exploration_running_loading'}
        return {}

    def home(self,raw,im,facts):
        out={}
        if (self.enabled or self.resource_probe) and self.hit(im,'home_crystal.png',[826,110,862,149],.95):
            n=self.number(raw,im,[918,116,991,144])
            if n is not None:out['exploration_balance']=n
        return out

class ExplorationCycle:
    def __init__(self,w):
        self.w=w;self.task=w.store.flag(w.id,'exploration_task') or {}
        self.last_input=-1e9;self.attempts={}
        self.request_callback=None

    # ---- 2026-11-28 owner request '탐색 8시간 시작' (design 06, crystal_policy single exception) ----
    REQUEST_FLAG='exploration_request'
    REQUEST_TTL=6*3600
    REQUEST_MAX_OPENS=6
    REQUEST_RETRY_SECONDS=60
    REQUEST_REASONS={'insufficient_crystals':'크리스탈 150개 미만','energy_below_exploration_cost':'구매 뒤에도 번개 부족',
                     'resources_unverified':'번개·크리스탈 숫자 확인 실패','raid_target_unverified':'레이드 5단계 확인 실패',
                     'dungeon_select_unverified':'탐색 던전 선택 확인 실패','charge_entry_unverified':'충전 버튼 확인 실패',
                     'raid_entry_unverified':'레이드 입구 확인 실패','wrong_product':'다른 상품 확인창이 떠서 취소',
                     'kairos_entry_unverified':'카이로스 입구 확인 실패','kairos_target_unverified':'용의 던전 8시간 확인 실패',
                     'crystal_spending_disabled':'크리스탈 사용 허가 없음'}

    def crystals_ok(self):
        """Config-wide permission, the live one-time grant of THIS task's owner request, or (user 2026-12-04
        14:0x "탐색은 무조건") the standing exploration restart permission (IV only, daily limit)."""
        w=self.w
        return (crystal_policy.allowed(w.cfg) or crystal_policy.granted(w.store,w.id,'exploration',self.task.get('request_id'))
                or (not self.task.get('iv_bought') and crystal_policy.exploration_restart_ok(w.cfg,w.store,w.id)))

    def grant_only(self):
        return not crystal_policy.allowed(self.w.cfg) and self.crystals_ok()

    def recharge_ok(self):
        return bool(self.w.account.get('exploration',{}).get('recharge_enabled',True) or self.grant_only())

    def pending_request(self):
        r=self.w.store.flag(self.w.id,self.REQUEST_FLAG) or {}
        return r if isinstance(r,dict) and r.get('id') else None

    def request(self,cid,callback,*,source='remote'):
        """Owner request: make sure the account's 8-hour exploration is running; one IV purchase allowed."""
        w=self.w;now=time.time()
        if not managed(w.account):
            raise ValueError('탐색 대상(레이드 5단계·카이로스 용의 던전 8시간)이 설정되지 않은 계정입니다.')
        if w.operation or w.store.unresolved(w.id):raise ValueError('미확인 구매·판매를 먼저 확인해 주세요.')
        old=self.pending_request()
        if old and old.get('expires',0)>now:
            callback(cid,'cancelled',w.name+': 이미 접수된 탐색 8시간 요청이 진행 중입니다 · 그 결과로 알려 드립니다')
            return 'kept'
        if old:self.finish_request('failed','이전 탐색 요청 시간 초과')
        timer=self.timer()
        fresh=(timer.get('running') and type(timer.get('remaining')) is int and timer['remaining']>600
               and now-float(timer.get('read_at') or 0)<self.STALE_SECONDS and timer.get('source')!='ocr_failed')
        if fresh and not self.active:
            left=timer['remaining']//60
            callback(cid,'succeeded',w.name+f': 탐색 이미 진행 중 · 약 {left//60}시간 {left%60}분 남음 · 크리스탈 사용 없음')
            return 'running'
        w.store.flag(w.id,self.REQUEST_FLAG,{'id':str(cid),'created':now,'expires':now+self.REQUEST_TTL,'opens':0,'source':source})
        crystal_policy.grant(w.store,w.id,cid,'exploration',source=source,ttl=self.REQUEST_TTL)
        self.request_callback=callback
        if self.active and not self.task.get('request_id'):
            self.task['request_id']=str(cid);self.save()
        LOG.info('%s exploration request %s received (source=%s): one IV purchase allowed',w.id,cid,source)
        return 'queued'

    def request_can_start(self,o):
        w=self.w
        if w.operation or w.store.unresolved(w.id) or w.store.flag(w.id,'manual_pause'):return False
        if w.remote_ticket:return False
        act=getattr(w,'activity',None)
        if act is not None and act.active:return False
        arena=getattr(w,'arena_cycle',None)
        if arena is not None and (arena.phase or arena.request):return False
        for name in ('dimension_arena','world_boss','tower_cycle','challenge'):
            if getattr(getattr(w,name,None),'active',False):return False
        world=getattr(w,'world_cycle',None);wt=getattr(world,'task',None) or {}
        if world is not None and (getattr(world,'active',False) or wt.get('start_requested')):return False
        if time.time()-self.__dict__.get('request_opened_at',0)<self.REQUEST_RETRY_SECONDS:return False
        return w.streak>=2

    def finish_request(self,status,detail):
        w=self.w;req=self.pending_request() or {}
        rid=req.get('id') or self.task.get('request_id')
        if not rid:return
        g=crystal_policy.current(w.store,w.id) or {}
        used=g.get('request_id')==str(rid) and bool(g.get('used_at'))
        crystal_policy.revoke(w.store,w.id,rid)
        w.store.flag(w.id,self.REQUEST_FLAG,{})
        if self.task.get('request_id'):
            self.task.pop('request_id',None);self.save()
        self.resume_world_after_request()
        text=w.name+': '+detail+(' · 크리스탈 150 사용(요청 1회 허가)' if used else ' · 크리스탈 사용 없음')
        callback,self.request_callback=self.request_callback,None
        LOG.info('%s exploration request %s %s: %s',w.id,rid,status,text)
        try:w.history.append((time.time(),text))
        except Exception:pass
        if callback:callback(rid,status,text)

    def resume_world_after_request(self):
        """World Arena batch interrupted for this request (after its match) continues (same as World Boss)."""
        w=self.w;previous=w.store.flag(w.id,'exploration_return_world') or {}
        world=getattr(w,'world_cycle',None)
        if (world is not None and previous.get('batch_id')
                and (world.task.get('batch_request') or {}).get('id')==previous['batch_id']
                and previous.get('day')==world.task.get('day') and not w.store.flag(w.id,'manual_pause')):
            world.task.update(enabled=True,no_more_matches=False,
                start_requested={'batch':world.task['batch_request']['limit'],'at':time.time(),
                                 'return_from_dungeon':True,'until_empty':bool(world.task['batch_request'].get('until_empty'))})
            if world.runtime:world.runtime.queue_blocked=False
            world.save()
            LOG.info('%s World Arena batch %s resumes after exploration request',w.id,previous['batch_id'])
        if previous:w.store.flag(w.id,'exploration_return_world',False)

    def request_tick(self,o,now=None):
        """Expire an old request; at an idle village open exploration for a pending one.
        True = began; 'folded' = the open repeat window was folded toward the village."""
        w=self.w;req=self.pending_request()
        if not req:return False
        busy=self.active and any(self.task.get(k) for k in ('start_sent','purchase_sent','operation'))
        if time.time()>req.get('expires',0) and not busy:
            if self.active:self.task.pop('request_id',None);self.save()
            self.finish_request('failed','6시간 안에 탐색을 시작하지 못함');return False
        if self.active:
            if not self.task.get('request_id'):self.task['request_id']=req['id'];self.save()
            return False
        if (o.state=='running' and o.facts.get('battle_supported') is True
                and getattr(w,'expected',None) in (None,{'running'}) and self.request_can_start(o)):
            # 2026-12-04 08:41~08:50 옥절: the request waited 9 min because the (Ameria) repeat
            # window stayed open and nothing else folded it (the Arena probe was not due). Fold it
            # with the guarded Arena fold (battle keeps running in the background, as the morning
            # routine and daily missions do); the village then opens exploration (reservation).
            arena=getattr(w,'arena_cycle',None)
            if arena is not None and arena.tap(o,'arena_peek',[934,81],time.monotonic() if now is None else now):
                w.expected=None
                LOG.info('%s exploration request %s: folding the repeat window toward the village',w.id,req['id'])
                return 'folded'
            return False
        if o.state!='dungeon_home' or not self.request_can_start(o):return False
        req['opens']=int(req.get('opens',0))+1;w.store.flag(w.id,self.REQUEST_FLAG,req)
        if req['opens']>self.REQUEST_MAX_OPENS:
            self.finish_request('failed',f'탐색 창을 {self.REQUEST_MAX_OPENS}번 열어도 시작을 확인하지 못함');return False
        self.request_opened_at=time.time()
        self.begin();self.task.update(request_id=req['id'],probe=True);self.save()
        LOG.info('%s exploration request %s: opening exploration (try %d)',w.id,req['id'],req['opens'])
        return True

    @property
    def active(self):return bool(self.task.get('enabled'))
    def save(self):self.w.store.flag(self.w.id,'exploration_task',self.task)

    def begin(self):
        self.attempts={}
        self.task={'enabled':True,'id':uuid.uuid4().hex,'phase':'claim','started':time.time(),
                   'target':self.w.account.get('exploration',{}).get('target')};self.save()

    def pause(self,reason):self.save();self.w.pause(reason);return True

    def finish_operation(self):
        w=self.w;oid=self.task.get('operation')
        if oid:w.store.finish(oid,'confirmed')
        self.task.pop('operation',None);self.task.pop('operation_kind',None)
        w.operation=None;w.recovering_sale=False;self.save()

    FOREIGN_HOME_REASONS={'exploration_sale_unverified','exploration_screen_unverified','exploration_transition_unverified'}

    def recover(self,o):
        w=self.w;t=self.task
        if w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause'):return False
        if (w.reason in {'exploration_start_unverified','exploration_screen_unverified'}
                and self.active and t.get('start_sent') and o.state=='exploration_running'
                and not t.get('operation') and not w.operation and not w.store.unresolved(w.id)):
            fresh=w.rec.recognize(w.device.capture())
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return False
            if (w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause')
                    or w.operation or w.store.unresolved(w.id)):return False
            t.pop('unknown_since',None);self.save();w.resume()
            LOG.info('%s exploration start recovered on verified running screen',w.id)
            return True
        if (w.reason in {'exploration_start_unverified','exploration_screen_unverified'}
                and self.active and o.state=='exploration_reservation' and o.facts.get('confirmed') is True
                and o.facts.get('remember_state') in {'checked','unchecked'}
                and not t.get('reservation_sent') and not t.get('operation')
                and not w.operation and not w.store.unresolved(w.id)):
            fresh=w.rec.recognize(w.device.capture())
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return False
            if w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause'):return False
            t.pop('unknown_since',None);self.save();w.resume();return True
        if (w.reason in {'exploration_screen_unverified','exploration_transition_unverified'}
                and self.active and t.get('phase')=='exit' and o.state=='exploration_raid_detail'
                and o.facts.get('close_xy')
                and not any(t.get(k) for k in ('operation','operation_kind','start_sent','purchase_sent','product_verified'))
                and not w.operation and not w.store.unresolved(w.id)):
            fresh=w.rec.recognize(w.device.capture())
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return False
            if (w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause')
                    or w.operation or w.store.unresolved(w.id)):return False
            # Resume only the verified, nonfinancial exit. The next tick owns
            # its guarded close; recovery itself never sends an input.
            t.pop('unknown_since',None);self.save();w.resume()
            LOG.info('%s exploration exit recovered on verified raid detail',w.id)
            return True
        if w.reason in {'exploration_screen_unverified','exploration_transition_unverified'} and self.release_for_repeat(o):
            w.resume();return True
        if w.reason in {'exploration_screen_unverified','exploration_transition_unverified'} and self.release_for_arena(o):
            w.resume();return True
        if (w.reason in {'exploration_screen_unverified','exploration_transition_unverified'}
                and self.active and t.get('phase')=='claim' and o.state=='dungeon_promotion'
                and o.facts.get('close_verified')
                and not any(t.get(k) for k in ('operation','start_sent','purchase_sent','product_verified','sale_verified'))
                and not w.operation and not w.store.unresolved(w.id)):
            fresh=w.rec.recognize(w.device.capture())
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return False
            if w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause'):return False
            t.pop('unknown_since',None);self.save()
            w.resume();return True # The shared verified overlay handler owns closing.
        if (w.reason in self.FOREIGN_HOME_REASONS and o.state=='dungeon_home'
                and not any(t.get(k) for k in ('operation','operation_kind','purchase_sent','product_verified'))
                and not w.operation and not w.store.unresolved(w.id)):
            # 2026-12-08 17:49/23:06 옥절 (user 12-09 "옥절은 왜저렇게 자꾸 멈춰요 ? 조치좀해요 제대로"; also 다에·희옥
            # 23:07-23:45): the sale warning/confirm opened with no input of ours (a person was selling the
            # exploration loot / summoning). Refusing that sale is right, but the pause then lasted until a
            # manual resume (2h17m, 41m) although the screen was back on the village. With no sale or purchase
            # of ours, two village checks a minute apart (two matching captures each) resume management. The
            # foreign sale screen itself is never answered. All accounts.
            fresh=w.rec.recognize(w.device.capture())
            if fresh.state!='dungeon_home':
                t.pop('foreign_home_seen',None);self.save();return False
            seen=t.get('foreign_home_seen',0)+1
            t['foreign_home_seen']=seen;self.save()
            if seen<2:return False
            if (w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause')
                    or w.operation or w.store.unresolved(w.id)):return False
            t.pop('foreign_home_seen',None);t.pop('unknown_since',None);self.save()
            LOG.info('%s %s recovered: village verified twice, no sale/purchase of ours',w.id,w.reason)
            w.resume();return True
        if w.reason in self.FOREIGN_HOME_REASONS and t.pop('foreign_home_seen',None) is not None:self.save()
        if (w.reason=='exploration_sale_unverified' and t.get('operation_kind')=='sale'
                and t.get('operation') and o.state in {'exploration_loot','exploration_loot_sold'}
                and o.facts.get('sold_verified')):
            rows=w.store.unresolved(w.id)
            if len(rows)!=1 or rows[0][0]!=t['operation']:return False
            fresh=w.rec.recognize(w.device.capture())
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return False
            if w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause'):return False
            # Reopen selection to audit zero remaining targets. SOLD alone
            # does not confirm the ledger and never authorizes another sale.
            t['sold_seen']=True;self.save();w.resume();return True
        if (t.get('operation_kind')=='purchase' and t.get('operation') and o.state=='purchase_done'
                and o.facts.get('completed') in (True,'true','1')
                and any(row[0]==t['operation'] for row in w.store.unresolved(w.id))):
            context=w.store.purchase_context(t['operation']) or {}
            if context.get('purpose')!='exploration' or context.get('price')!=150 or context.get('gain')!=500:return False
            self.finish_operation();t.update(phase='close_purchase',recharge_checked=True);self.save();w.resume();return True
        return False

    def release_for_dungeon_entry(self,o):
        """2026-12-13 15:34 다에: a dungeon entry (world map / Cairos list) of a pending dungeon ticket is not an
        exploration screen. An unstarted claim gives that route back instead of pausing after 180 s; it is
        retried later from the village. Never a purchase, sale or issued start."""
        w=self.w;t=self.task
        ticket=w.remote_ticket or {}
        if (not self.active or t.get('phase')!='claim'
                or o.state not in {'dungeon_world','dungeon_list','dungeon_map'}
                or not str(ticket.get('action','')).startswith('dungeon:') or ticket.get('home_only')
                or any(t.get(k) for k in ('operation','operation_kind','start_sent','purchase_sent','product_verified','sale_verified'))
                or w.operation or w.store.unresolved(w.id)):return False
        t.update(enabled=False,phase='deferred',suspended_by='dungeon_entry',deferred_at=time.time(),
                 retry_after=time.time()+600)
        t.pop('unknown_since',None);self.save()
        LOG.info('%s unstarted exploration claim gives way to the dungeon entry on %s',w.id,o.state)
        return True

    def release_for_repeat(self,o):
        """A stale, unstarted claim cannot own a verified normal repeat battle.

        Never retire a purchase, sale or issued exploration start this way.
        Both independently captured frames must identify the same supported
        dungeon before handing its completion back to normal management.
        """
        w=self.w;t=self.task
        # 2026-11-26 19:34-19:37 account1: a probe claim began on a village peek,
        # then the automatic Inferas batch reopened its window (dimension_running).
        # The claim counted that window as unknown for 180 s and paused
        # 'exploration_screen_unverified'. A verified running dimension batch owns
        # the screen like a normal repeat battle; the claim waits for the next peek.
        dimension=getattr(w,'dimension_cycle',None)
        dimension_batch=(o.state=='dimension_running' and bool(getattr(dimension,'active',False))
                         and o.facts.get('stage')==5 and o.facts.get('region') in (dimension.task.get('regions') or []))
        repeat_batch=(o.state in {'running','finished','sold'} and o.facts.get('battle_supported') is True
                      and o.facts.get('dungeon') in SUPPORTED_DUNGEONS)
        if (not self.active or t.get('phase')!='claim'
            or not (repeat_batch or dimension_batch)
            or any(t.get(k) for k in ('operation','operation_kind','start_sent','purchase_sent','product_verified','sale_verified'))
            or w.operation or w.store.unresolved(w.id) or w.stop.is_set() or w.emergency.is_set()
            or w.store.flag(w.id,'manual_pause')):return False
        fresh=w.rec.recognize(w.device.capture())
        if (fresh.state,fresh.facts)!=(o.state,o.facts):return False
        if w.stop.is_set() or w.emergency.is_set() or w.store.flag(w.id,'manual_pause'):return False
        t.update(enabled=False,phase='deferred',suspended_by='normal_repeat',deferred_at=time.time())
        t.pop('unknown_since',None);self.save()
        LOG.info('%s abandoned unstarted exploration claim; verified %s %s owns screen',w.id,
                 o.facts.get('dungeon') or o.facts.get('region'),o.state)
        return True

    def release_for_arena(self,o):
        """An unstarted claim cannot monopolize home/map with usable wings."""
        w=self.w;t=self.task
        from .morning_routine import exploration_first
        if exploration_first(w):return False
        request=getattr(w.arena_cycle,'request',None) or {}
        # 2026-11-28: an owner '탐색 8시간' request is not displaced by automatic Arena (5+ wings);
        # an explicit Arena request still goes first and the exploration request waits.
        if t.get('request_id') and not (request and not request.get('returning')):return False
        minimum=1 if request and not request.get('returning') else 5
        home=o.state=='dungeon_home'
        world=(o.state=='dungeon_map' and o.facts.get('arena_layout','').startswith('arena_world')
               and o.facts.get('arena_action')=='arena_building' and o.facts.get('world_return_xy'))
        if (not self.active or t.get('phase')!='claim' or not (home or world)
                or o.facts.get('exploration_complete') and (
                    (w.remote_ticket or {}).get('action','').startswith('dungeon:')
                    or (getattr(w,'activity',None) and w.activity.active
                        and w.activity.task.get('goal','').startswith('dungeon:')))
                or (w.cfg.get('stable_frames',2)>2 and w.streak<w.cfg['stable_frames'])
                or type(o.facts.get('wings')) is not int or o.facts['wings']<minimum
                or any(t.get(k) for k in ('operation','start_sent','purchase_sent','product_verified','sale_verified'))
                or w.operation or w.store.unresolved(w.id) or w.stop.is_set() or w.emergency.is_set()
                or w.store.flag(w.id,'manual_pause')):return False
        fresh=w.rec.recognize(w.device.capture())
        if (fresh.state,fresh.facts)!=(o.state,o.facts):return False
        if w.stop.is_set() or w.emergency.is_set() or w.store.flag(w.id,'manual_pause'):return False
        t.update(enabled=False,suspended_by='arena',deferred_at=time.time())
        t.pop('unknown_since',None);self.save()
        LOG.info('%s exploration claim deferred for fresh wings=%s',w.id,o.facts['wings'])
        return True

    def read_remaining(self,image):
        """Remaining time on the running exploration window (Windows OCR)."""
        if image is None:return None
        try:
            from .tower_text import read
            from .framecache import normalized_rgb
            box=(40,60,958,520)
            native=image.crop([round(v*image.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])
            crops=[c.resize((c.width*2,c.height*2),Image.Resampling.BICUBIC) for c in (native,normalized_rgb(image).crop(box))]
            return read(crops,'exploration_running')
        except Exception:
            return None

    # 2026-11-12 user: the in-game exploration timer does NOT run while a repeat
    # battle runs. Keep "remaining seconds" and only count it down while no
    # repeat battle is running; a wall-clock due time would be wrong.
    TIMER_FLAG='exploration_timer'
    URGENT_SECONDS=300        # retry spacing while the timer is unknown/stale/overdue
    # User 2026-12-04 "탐색전투는 10분에 한번은 체크해야지": the window is opened again when the last
    # check (reading or unreadable attempt) is 10 minutes old (was 2 h / 30 min).
    CHECK_SECONDS=600
    OCR_RETRY_SECONDS=600     # after an unreadable timer, do not reopen sooner (was 1800)
    STALE_SECONDS=7200        # owner request: a running reading younger than this answers '이미 진행 중'

    def timer(self):
        if not hasattr(self,'_timer'):
            self._timer=dict(self.w.store.flag(self.w.id,self.TIMER_FLAG) or {})
            self._timer_saved=time.time()
        return self._timer

    def set_timer(self,**data):
        now=time.time()
        timer={'repeat':self.timer().get('repeat',False),'flow_at':now,'updated':now,**data}
        self._timer=timer;self._timer_saved=now
        self.w.store.flag(self.w.id,self.TIMER_FLAG,timer)

    @staticmethod
    def repeat_running(o):
        """True/False when this frame proves whether a repeat battle runs, else None."""
        s,f=o.state,o.facts
        if s in {'running','dimension_running'}:return True
        if s in {'finished','sold','restart','dungeon_restart','dimension_finished',
                 'sell_select','sell_confirm','dungeon_world','dungeon_list'}:return False
        if s=='dungeon_home':return bool(f.get('battle_button'))
        return None

    def account_time(self,o,now=None):
        """Count the exploration timer down only while no repeat battle runs."""
        now=time.time() if now is None else now
        timer=self.timer()
        repeat=self.repeat_running(o)
        if not timer:return
        changed=False
        if timer.get('running') and type(timer.get('remaining')) in (int,float) and not timer.get('complete'):
            dt=now-timer.get('flow_at',now)
            if dt>0 and not timer.get('repeat'):
                timer['remaining']=max(0,timer['remaining']-dt);changed=True
        timer['flow_at']=now
        flipped=repeat is not None and repeat!=timer.get('repeat')
        if flipped:timer['repeat']=repeat;changed=True
        if changed and (flipped or now-getattr(self,'_timer_saved',0)>=60 or timer.get('remaining')==0):
            self.w.store.flag(self.w.id,self.TIMER_FLAG,timer);self._timer_saved=now

    def timer_view(self):
        return dict(self.timer())

    def probe_urgency(self,now=None):
        """'urgent' (unknown/stale/overdue), 'wait' (recently unreadable) or None (known)."""
        now=time.time() if now is None else now
        timer=self.timer()
        if timer.get('complete'):return None              # the COMPLETE marker path owns this
        failed=timer.get('ocr_failed_at')
        if failed and now-failed<self.OCR_RETRY_SECONDS:return 'wait'
        remaining=timer.get('remaining')
        if not timer.get('running') or type(remaining) not in (int,float):return 'urgent'
        if remaining<=0:return 'urgent'                   # should be COMPLETE by now
        if now-timer.get('read_at',0)>self.CHECK_SECONDS:return 'urgent'
        return None

    def idle_probe_due(self,o,raid_target,dungeon_pending):
        """Open the exploration window only when its state or time is not known.

        Never interrupts Arena, World Arena, a user activity or a user dungeon
        change. The return to the dungeon after an Arena check (an 'initial'
        dungeon ticket) is a safe gap: the dungeon ticket waits for this check.
        """
        w=self.w;f=o.facts
        if not raid_target or f.get('exploration_complete'):return False
        if not (f.get('menu')=='repeat' or f.get('facility_button')):return False
        ticket=w.remote_ticket or {}
        if dungeon_pending and not ticket.get('initial'):return False
        if ticket and not ticket.get('initial'):return False
        # 2026-12-13 15:33:57 다에 (user "다에조치해"): the energy hold had just tapped open_repeat for the idle
        # death return; 0.6 s later this probe began on the not-yet-changed village frame, the screen became
        # the world map (not an exploration screen) and the claim paused 'exploration_screen_unverified' 180 s
        # later. The 'initial' gap is only safe before that ticket's first tap. All accounts.
        if getattr(w,'expected',None):return False
        arena_request=getattr(w.arena_cycle,'request',None) or {}
        if (w.arena_cycle.phase or (arena_request and not arena_request.get('returning'))
                or w.operation or w.store.unresolved(w.id)):return False
        activity=getattr(w,'activity',None)
        if activity and activity.active:return False
        world=getattr(w,'world_cycle',None)
        if world and (world.active or getattr(world,'task',{}).get('start_requested')):return False
        urgency=self.probe_urgency()
        if urgency!='urgent':return False
        if time.time()-(w.store.flag(w.id,'exploration_probe_at') or 0)<self.URGENT_SECONDS:return False
        return True

    def tick(self,o,now):
        w=self.w;t=self.task;s=o.state;f=o.facts
        # 2026-11-29 13:12 account3: the exploration sale question ('… 마나석에 모두 판매하시겠습니까?') was
        # read by the generic dungeon recognizer as 'sell_confirm' (exploration anchors missed), so this
        # task saw an unknown screen for 180 s and paused 'exploration_screen_unverified'. Right after our
        # own 'sell_exploration_runes' tap, a verified generic sale question is this task's confirm popup.
        if (s=='sell_confirm' and getattr(w,'last_action',None)=='sell_exploration_runes'
                and f.get('sale_confirmed') in (True,'true','1') and not t.get('operation')):
            s='exploration_sale_confirm';f={**f,'xy':[414,341]}
        # 2026-12-14 09:04 칸다소바 (user "칸다소바 왜또멈췄니"): the exploration sale of a selection holding a 6-star
        # legendary rune raised '6성 전설 등급이거나 6성 +12이상 강화된 룬이 포함되어 있습니다' with '오늘 하루 다시보지
        # 않기'. The exploration anchors know only the gem/grindstone warning, so the generic 'sale_warning' read
        # was an unknown screen for 180 s -> 'exploration_screen_unverified'. Same rule as the dungeon/Inferas
        # sale (design 07 11-09 '판매 경고도 자동 예', 11-19 tick '다시보지 않기' once, then 예), only for the sale
        # this task itself sent. All accounts (same profile points).
        if (s=='sale_warning' and f.get('warning_confirmed') in (True,'true','1')
                and t.get('operation_kind')=='sale' and t.get('operation')):
            acts=w.rec.profile.get('actions',{});size=w.rec.profile.get('size') or [1920,1080]
            def point(key,default):
                raw=acts.get(key)
                return [raw[i]*SIZE[i]/size[i] for i in range(2)] if raw else default
            unticked=(f.get('dont_show_label') in (True,'true','1') and f.get('dont_show_state')=='unchecked')
            if unticked and t.get('dont_show_operation')!=t.get('operation'):
                s='exploration_sale_warning_dont_show';f={**f,'xy':point('check_sale_warning_dont_show',[399,292])}
            elif unticked and time.time()-float(t.get('dont_show_at') or 0)<2:
                return True
            else:
                s='exploration_sale_warning';f={**f,'xy':point('confirm_sale_warning',[413,373])}
        # raid_target = a managed exploration target (chaos5 raid or Kairos dragon, design 06 12-14);
        # chaos/dragon pick that target's own screens.
        target=target_of(w.account);raid_target=target in TARGETS
        chaos=target=='chaos5';dragon=target=='kairos_dragon8'
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return bool(self.active)
        if not w.cfg.get('exploration_enabled',True):return False
        # 2026-11-22 22:31/22:35 accounts 1·2: an exploration check that began just before a
        # Dimension Arena request kept its unknown-screen clock running behind the arena;
        # one unread battle frame (passive banner) then paused 'exploration_screen_unverified'.
        # Another owner on screen pauses this clock; exploration resumes on its own screens.
        darena=getattr(w,'dimension_arena',None);boss=getattr(w,'world_boss',None)
        owner=((darena is not None and getattr(darena,'active',False)) or getattr(w.arena_cycle,'phase','')
               or (boss is not None and getattr(boss,'active',False)))
        if self.active and owner and not s.startswith('exploration_') and not t.get('operation'):
            if t.pop('unknown_since',None) is not None:self.save()
            return False
        if self.active and self.release_for_repeat(o):return False
        if self.active and self.release_for_dungeon_entry(o):return False
        # release_for_arena obtains its own second fresh observation. Do not
        # consume an old timeout on the first frame after restarting.
        if self.active and not f.get('exploration_complete') and self.release_for_arena(o):return False
        ticket=w.remote_ticket or {}
        activity=getattr(w,'activity',None)
        dungeon_pending=(ticket.get('action','').startswith('dungeon:') and not ticket.get('home_only')
                         or activity and activity.active and activity.task.get('goal','').startswith('dungeon:'))
        if s=='dungeon_home' and f.get('exploration_complete') and not self.timer().get('complete'):
            self.set_timer(complete=True,running=False,remaining=0,read_at=time.time(),source='complete_marker')
        try:
            if self.request_tick(o,now)=='folded':return True
        except Exception:LOG.exception('%s exploration request check failed',w.id)
        t=self.task
        if not self.active:
            if s=='dungeon_home' and time.time()<t.get('retry_after',0):return False
            if s=='dungeon_home' and f.get('exploration_complete') and w.arena_cycle.phase=='probe' and not w.arena_cycle.request:
                w.arena_cycle.set_phase('')
            if (s=='dungeon_home' or s=='dungeon_map' or s.startswith('arena_')) and w.arena_cycle.phase in {'probe','drain','return'}:return False
            probe=(s=='dungeon_home' and not f.get('exploration_complete') and not t.get('funds_wait')
                   and self.idle_probe_due(o,raid_target,dungeon_pending))
            if not (s.startswith('exploration_') or probe or (s=='dungeon_home' and
                    (f.get('exploration_complete') or t.get('funds_wait')))):return False
            if w.operation or w.store.unresolved(w.id):return s.startswith('exploration_')
            if activity and activity.active and not dungeon_pending and s=='dungeon_home':return False
            if t.get('funds_wait') and s=='dungeon_home':
                if type(f.get('exploration_balance')) is int and f['exploration_balance']>=MIN_RECHARGE_BALANCE:
                    self.begin();t=self.task
                elif (raid_target and 'exploration_balance' not in f and not dungeon_pending):
                    # Current village layouts may not expose the old scout
                    # balance ROI. Reopen to READ the real shop, never authorize
                    # a purchase from stale display telemetry. Failed attempts
                    # get a bounded retry delay on return to the village.
                    self.begin();t=self.task;t['probe']=True;self.save()
                elif (not dungeon_pending and not raid_target and type(f.get('energy')) is int
                      and f['energy']<100 and type(f.get('wings')) is int and f['wings']<5):
                    return self.pause('exploration_funds_wait')
                else:return False
            if s=='dungeon_home' and f.get('exploration_complete') and not w.operation and not w.store.unresolved(w.id):self.begin();t=self.task
            elif probe:
                # User 2026-11-12: open the window when the exploration state or
                # its remaining time is unknown/stale/overdue; never guess.
                self.begin();t=self.task;t['probe']=True;self.save()
                w.store.flag(w.id,'exploration_probe_at',time.time())
                LOG.info('%s exploration state/time unknown; opening it to check',w.id)
            elif s=='exploration_reservation' and not w.store.unresolved(w.id):
                self.begin();t=self.task;t.update(phase='exit',settle_only=True);self.save()
            elif s in {'exploration_result_closed','exploration_result_open','exploration_preparation','exploration_unowned_purchase'} and not w.store.unresolved(w.id):self.begin();t=self.task
            elif not self.active:return s.startswith('exploration_')
        if w.remote_ticket and w.remote_ticket.get('action')=='purchase':return False
        transition=getattr(w,'activity',None)
        if transition is None:transition=getattr(w,'activity_transition',None)
        if transition is not None and transition.active and transition.task.get('goal')=='pause':
            # User 2026-11-10: a finished exploration is always restarted (buying
            # 500 energy when needed); only an explicit user pause settles and closes.
            t['phase']='exit';t['settle_only']=True;self.save()
        rows=w.store.unresolved(w.id)
        if rows and (len(rows)!=1 or rows[0][0]!=t.get('operation')):return True
        if rows and t.get('operation_kind')=='purchase' and s!='purchase_done':
            if time.time()-t.get('financial_at',time.time())>30:return self.pause('exploration_purchase_unverified')
            return True  # A different view can never confirm or replay a purchase.
        if (t.get('operation') and time.time()-t.get('financial_at',time.time())>30
                and s in {'exploration_purchase','exploration_sale_confirm'}):
            return self.pause('exploration_purchase_unverified' if t.get('operation_kind')=='purchase' else 'exploration_sale_unverified')
        if ticket and 'expires' in ticket:
            if t.get('owner_ticket_id')==ticket['id']:
                ticket['expires']+=max(0,now-t.get('owner_clock',now))
            t.update(owner_ticket_id=ticket['id'],owner_clock=now)
        w.expected=None
        if s.startswith('exploration_') or (s=='purchase_done' and t.get('operation_kind')=='purchase'):
            t.pop('unknown_since',None)
        action=None;xy=None;financial=None
        if s=='exploration_reservation':
            if not f.get('confirmed') or w.operation or rows:return True
            if t.get('reservation_sent'):
                if time.time()-t['reservation_at']>30:return self.pause('exploration_reservation_unverified')
                return True
            remembered=f.get('remember_state')
            if remembered!='checked':
                if t.get('reservation_checkbox_sent'):
                    if time.time()-t['reservation_checkbox_at']>15:return self.pause('exploration_reservation_checkbox_unverified')
                    return True
                if remembered!='unchecked':return True
                action='check_exploration_reservation_today';xy=f.get('remember_xy')
            else:
                accept=bool(t.get('start_sent') and t.get('verified_restart_target')
                            and t.get('phase')!='exit' and not t.get('settle_only'))
                action='confirm_exploration_reservation' if accept else 'cancel_exploration_reservation'
                xy=f['xy'] if accept else f['cancel_xy']
        elif s=='dungeon_home':
            if t.get('phase')=='exit':
                if t.get('request_id'):
                    reason=t.get('wait_reason') or ('settle_only' if t.get('settle_only') else '')
                    self.finish_request('failed','탐색 8시간 시작 못함 · '+(
                        '사용자 일시정지로 정리만 함' if reason=='settle_only' else
                        self.REQUEST_REASONS.get(reason,'탐색 시작 확인 실패'+(' ('+reason+')' if reason else ''))))
                t.update(enabled=False,finished=time.time())
                if t.get('wait_reason') or t.get('funds_wait'):
                    t['retry_after']=time.time()+600
                self.save()
                if t.get('funds_wait') and not dungeon_pending and not raid_target:
                    w.store.flag(w.id,'arena_return_dragon',True)
                    return self.pause('exploration_funds_wait')
                return False
            point=f.get('exploration_complete_xy')
            if not point and f.get('exploration_complete') and not f.get('dungeon_complete'):
                point=f.get('facility_button')
            if f.get('menu')=='repeat':action='open_exploration';xy=[562,514]
            elif point:action='select_exploration_facility';xy=point
            elif t.get('probe') and t.get('phase')!='exit' and f.get('facility_button'):
                action='select_battle_facility';xy=f['facility_button']
            elif t.get('phase')=='choose_raid' and f.get('facility_button'):
                action='select_battle_facility';xy=f['facility_button']
        elif s=='exploration_result_closed':
            # 2026-11-11 18:58 account1: after the loot was sold and closed, the
            # result panel's '다시하기' button pops in late, so the opened panel
            # briefly matched 'closed'. Claiming again reopened the sold loot and
            # tripped the 3-attempt guard. Once sold, wait for the button.
            if t.get('sale_verified'):
                since=t.setdefault('closed_after_sale_since',time.time())
                if time.time()-since<12:self.save();return True
            action='claim_exploration';xy=f['xy']
        elif s in {'exploration_loot','exploration_loot_sold'}:
            if t.get('operation_kind')=='sale' and not f.get('sold_verified'):
                # 2026-12-14 09:22 칸다소바: the warning '예' came 18 min after the sale question (the account was
                # paused on the warning), so the 15 s SOLD wait counted from the old sale input and paused at once.
                # Count from our latest sale input (question, warning or its tick).
                last=max(t.get('financial_at',0),t.get('sale_confirm_at',0),t.get('warning_at',0),t.get('dont_show_at',0))
                if time.time()-last<15:return True
                return self.pause('exploration_sale_unverified')
            if t.get('operation_kind')=='sale' and f.get('sold_verified'):t['sold_seen']=True;self.save()
            if t.get('sale_verified'):action='close_exploration_loot';xy=f.get('close_xy',[884,49])
            else:action='open_exploration_sale';xy=f['xy']
        elif s=='exploration_selection':
            if f.get('targets')==0:
                if t.get('operation_kind')=='sale' and not (t.get('sold_seen') and t.get('verify_selection_opened')):
                    return self.pause('exploration_sale_unverified')
                self.finish_operation();t['sale_verified']=True;self.save()
                action='cancel_exploration_selection';xy=[809,494]
            elif t.get('operation'):
                # 2026-11-13 08:56 account1: the grid showed again for ~1 s, then
                # the '영웅 등급 이상의 보석/연마석' warning popped in. Wait for it.
                last=max(t.get('financial_at',0),t.get('sale_confirm_at',0),t.get('warning_at',0))
                if time.time()-last<15:return True
                return self.pause('exploration_sale_incomplete')
            else:
                w.rec.validate_live(w.account.get('sale_conditions_confirmed'),False)
                action='sell_exploration_runes';xy=f['xy']
        elif s=='exploration_sale_confirm':
            if t.get('operation'):return True
            if w.last_action!='sell_exploration_runes':return self.pause('exploration_sale_unverified')
            action='confirm_exploration_sale';xy=f['xy'];financial='sale'
        elif s=='exploration_sale_warning_dont_show':
            action='check_exploration_sale_warning_dont_show';xy=f['xy']
        elif s=='exploration_sale_warning':
            if (t.get('operation_kind')!='sale' or not t.get('operation')
                    or not w.account.get('sale_conditions_confirmed')):
                return self.pause('exploration_sale_unverified')
            if t.get('warning_sent'):
                if time.time()-t.get('warning_at',0)>30:return self.pause('exploration_sale_unverified')
                return True
            action='confirm_exploration_sale_warning';xy=f['xy']
        elif s=='exploration_result_open':
            if not t.get('sale_verified'):action='inspect_exploration_rewards';xy=[335,303]
            elif t.get('phase')=='exit':action='close_exploration_result';xy=[933,81]
            elif raid_target:
                if ((chaos and (f.get('raid'),f.get('difficulty'),f.get('hours'))==('chaos',5,8))
                        or (dragon and (f.get('kairos'),f.get('hours'))==('dragon',8))):
                    t['verified_restart_target']=True;self.save()
                    action='restart_exploration';xy=f['xy']
                elif f.get('choose_dungeon_xy'):
                    if t.get('phase')!='charge_check':
                        t['phase']='choose_raid';self.save()
                    action='choose_exploration_dungeon';xy=f['choose_dungeon_xy']
                else:
                    t.update(phase='exit',wait_reason='dungeon_select_unverified');self.save()
                    action='close_exploration_result';xy=[933,81]
            else:action='restart_exploration';xy=f['xy']
        elif s=='exploration_lobby' and t.get('phase')=='exit':
            action='close_exploration_lobby';xy=f['xy']
        elif s=='exploration_lobby' and raid_target:
            if t.get('phase')=='charge_check' and f.get('energy_plus_xy'):
                action='open_exploration_charge';xy=f['energy_plus_xy']
            elif t.get('phase')!='charge_check' and f.get('kairos_xy' if dragon else 'raid_xy'):
                action,xy=('open_exploration_kairos',f['kairos_xy']) if dragon else ('open_exploration_raid',f['raid_xy'])
            else:
                reason=('charge_entry_unverified' if t.get('phase')=='charge_check' else
                        'kairos_entry_unverified' if dragon else 'raid_entry_unverified')
                t.update(phase='exit',wait_reason=reason);self.save()
                action='close_exploration_lobby';xy=f['xy']
        elif s=='exploration_raid_detail':
            if t.get('phase')=='exit' or not (chaos and (f.get('raid'),f.get('difficulty'))==('chaos',5)):
                if t.get('phase')!='exit':
                    t.update(phase='exit',wait_reason='raid_target_unverified');self.save()
                action='close_exploration_raid_detail';xy=f['close_xy']
            else:
                t['verified_restart_target']=True;self.save()
                action='open_exploration_duration';xy=f['xy']
        elif s=='exploration_duration':
            if t.get('phase')=='exit' or not t.get('verified_restart_target') or not chaos:
                t['phase']='exit';self.save()
                action='close_exploration_preparation';xy=f['close_xy']
            elif not f.get('eight_selected'):action='select_exploration_eight_hours';xy=f['eight_xy']
            elif not t.get('start_sent'):
                t['verified_raid_cost']=f['cost'];self.save()
                energy=getattr(w,'last_energy',None)
                energy=int(energy) if str(energy).isdigit() else None
                if (not self.crystals_ok() and type(f.get('cost')) is int
                        and energy is not None and energy<f['cost']):
                    # 2026-11-19 17:33 account1: with crystals off the 8-hour start
                    # (450) was pressed at 210 energy, only to open and close the shop.
                    t.update(phase='exit',funds_wait=True,wait_reason='crystal_spending_disabled',
                             needed_energy=f['cost']);self.save()
                    action='close_exploration_preparation';xy=f['close_xy']
                else:
                    action='start_exploration_eight_hours';xy=f['xy']
        elif s=='exploration_raid_check':
            if t.get('phase')=='exit':action='close_exploration_preparation';xy=[897,52]
            else:
                t.setdefault('raid_check_at',now)
                if now-t['raid_check_at']<25:return True
                t['phase']='exit';t['wait_reason']='raid_target_unverified';self.save()
                action='close_exploration_preparation';xy=[897,52]
        elif s=='exploration_kairos':
            # Kairos exploration window showing another dungeon: select 용의 던전 (its row is verified), else leave.
            # One tap on the 용의 던전 row; still not the verified view after it (another floor, or the row did not
            # react) -> leave, never repeat into exploration_transition_unverified.
            if t.get('phase')!='exit' and dragon and f.get('dragon_xy') and not t.get('dragon_row_sent'):
                action='select_exploration_kairos_dragon';xy=f['dragon_xy']   # marked once really sent (execute)
            else:
                if t.get('phase')!='exit':
                    t.update(phase='exit',wait_reason='kairos_target_unverified');self.save()
                action='close_exploration_preparation';xy=f.get('close_xy',[897,52])
        elif s=='exploration_preparation':
            t.pop('raid_check_at',None)
            raid_verified = ((f.get('raid')=='chaos' and f.get('difficulty')==5) if chaos else
                             f.get('kairos')=='dragon' if dragon else False) and (
                             f.get('hours')==8 and type(f.get('cost')) is int and 0<f['cost']<=500)
            if t.get('phase')=='exit':action='close_exploration_preparation';xy=[897,52]
            elif raid_target and not raid_verified:
                t['phase']='exit';t['wait_reason']='kairos_target_unverified' if dragon else 'raid_target_unverified';self.save()
                action='close_exploration_preparation';xy=[897,52]
            elif not f.get('eight_selected') and dragon and t.get('dragon_eight_sent',0)>=2:
                # the 8-hour box (with its 500 price) never showed as selected: unknown price/layout, leave.
                t.update(phase='exit',wait_reason='kairos_target_unverified');self.save()
                action='close_exploration_preparation';xy=[897,52]
            elif not f.get('eight_selected'):
                action='select_exploration_eight_hours';xy=f['eight_xy']   # counted once really sent (execute)
            elif not t.get('start_sent') and dragon:
                # Kairos 용의 던전 8 hours, verified on this window (title, 8-hour choice and its cost). Same rule as
                # the raid duration dialog: with no crystal permission and too little energy, do not press start.
                t.update(verified_restart_target=True,verified_raid_cost=f['cost']);self.save()
                energy=getattr(w,'last_energy',None)
                energy=int(energy) if str(energy).isdigit() else None
                if not self.crystals_ok() and energy is not None and energy<f['cost']:
                    t.update(phase='exit',funds_wait=True,wait_reason='crystal_spending_disabled',
                             needed_energy=f['cost']);self.save()
                    action='close_exploration_preparation';xy=[897,52]
                else:
                    action='start_exploration_eight_hours';xy=f['xy']
            elif not t.get('start_sent'):
                if raid_target and not t.get('recharge_checked'):
                    t.update(phase='charge_check',verified_raid_cost=f['cost']);self.save()
                    action='close_exploration_preparation';xy=[897,52]
                else:
                    action='start_exploration_eight_hours';xy=f['xy']
        elif (s in {'exploration_charge','charge_method'} or
              (s=='dungeon_energy_notice' and t.get('start_sent') and t.get('verified_raid_cost')
               and f.get('charge_shop_xy'))):
            # This dialog proves that the previous start did not launch a battle.
            t.pop('start_sent',None);self.save()
            if t.get('phase')=='exit':action='close_exploration_charge';xy=[744,155]
            elif raid_target and t.get('recharge_checked'):
                t.update(phase='exit',wait_reason='energy_below_exploration_cost');self.save()
                action='close_exploration_charge';xy=[744,155]
            else:
                action='open_exploration_shop'
                p=w.rec.profile
                xy=f.get('charge_shop_xy') or f.get('xy') or [
                    p['actions']['charge_shop'][i]*SIZE[i]/p['size'][i] for i in range(2)]
        elif s=='exploration_wrong_purchase':
            t.update(phase='exit',funds_wait=True,wait_reason='wrong_product');self.save()
            action='cancel_exploration_wrong_purchase';xy=f['xy']
        elif s=='exploration_unowned_purchase':
            # An orphan/manual dialog has no audited product-selection intent.
            # Cancel it; any later purchase needs a new verified IV selection.
            action='cancel_unowned_exploration_purchase';xy=f['xy']
        elif s=='exploration_shop':
            if raid_target and not t.get('verified_raid_cost'):return self.pause('exploration_raid_target_unverified')
            if t.get('phase') in {'exit','close_purchase'}:action='close_exploration_shop';xy=[970,57]
            elif (f.get('product'),f.get('gain'),f.get('price'))!=('IV',500,150):return self.pause('exploration_product_unverified')
            elif ((type(f.get('balance')) is int and f['balance']<MIN_RECHARGE_BALANCE) or
                  not self.recharge_ok() or not self.crystals_ok()):
                # User 2026-11-18: crystals are never spent; run only on natural energy.
                enough=raid_target and type(f.get('energy')) is int and f['energy']>=t['verified_raid_cost']
                t.update(phase='choose_raid' if enough else 'exit',recharge_checked=True,
                         funds_wait=not enough,wait_reason=None if enough else
                         ('crystal_spending_disabled' if not self.crystals_ok() else 'insufficient_crystals'));self.save()
                action='close_exploration_shop';xy=[970,57]
            elif type(f.get('balance')) is not int or type(f.get('energy')) is not int:
                t.setdefault('resource_since',time.time());self.save()
                if time.time()-t['resource_since']<=60:return True
                t.update(phase='exit',funds_wait=True,wait_reason='resources_unverified');self.save()
                action='close_exploration_shop';xy=[970,57]
            elif not raid_target and f['energy']>=500:
                action='close_exploration_shop';xy=[970,57]
            elif self.grant_only() and f['energy']>=t.get('verified_raid_cost',450):
                # 2026-11-28 one-time request grant: buy only when the 8-hour cost is not covered.
                t.update(phase='choose_raid',recharge_checked=True);self.save()
                action='close_exploration_shop';xy=[970,57]
            elif not t.get('purchase_sent'):
                # 2026-12-04 옥절: the dimmed purchase dialog could not re-read 1,185 (twice) though this shop
                # screen read it. Keep the shop reading for the dialog that this selection opens (below).
                t.update(shop_balance=f['balance'],shop_balance_at=time.time());self.save()
                action='select_exploration_product_iv';xy=f['xy']
        elif s=='exploration_purchase':
            if t.get('purchase_sent'):return True
            if (type(f.get('balance')) is not int and t.get('product_verified')
                    and type(t.get('shop_balance')) is int and time.time()-float(t.get('shop_balance_at') or 0)<=30):
                f=dict(f,balance=t['shop_balance'])   # same task, read on the shop screen seconds ago
            if (t.get('phase')=='exit' or (raid_target and not t.get('verified_raid_cost'))
                    or not self.crystals_ok() or not t.get('product_verified') or f.get('price')!=150 or f.get('gain')!=500
                    or type(f.get('balance')) is not int or f['balance']<MIN_RECHARGE_BALANCE
                    or type(f.get('energy')) is not int):
                t.update(phase='exit',funds_wait=True);self.save();action='cancel_exploration_purchase';xy=[586,344]
            else:action='confirm_exploration_purchase';xy=f['xy'];financial='purchase'
        elif s=='purchase_done' and (t.get('operation_kind')=='purchase' or t.get('phase')=='close_purchase'):
            if f.get('completed') not in (True,'true','1'):return True
            self.finish_operation();t.update(phase='close_purchase',recharge_checked=True);self.save()
            action='close_exploration_purchase';p=w.rec.profile
            xy=[p['actions']['close_purchase'][i]*SIZE[i]/p['size'][i] for i in range(2)]
        elif s=='shop' and t.get('phase') in {'exit','close_purchase'}:
            p=w.rec.profile;action='close_exploration_shop';xy=[p['actions']['close_shop'][i]*SIZE[i]/p['size'][i] for i in range(2)]
        elif s=='shop':
            if ((type(f.get('balance')) is int and f['balance']<MIN_RECHARGE_BALANCE) or not self.crystals_ok()
                    or (self.grant_only() and type(f.get('energy')) is int and f['energy']>=t.get('verified_raid_cost',501))):
                enough=raid_target and type(f.get('energy')) is int and f['energy']>=t.get('verified_raid_cost',501)
                t.update(phase='choose_raid' if enough else 'exit',recharge_checked=True,
                         funds_wait=not enough,wait_reason=None if enough else
                         ('crystal_spending_disabled' if not self.crystals_ok() else 'insufficient_crystals'));self.save()
                p=w.rec.profile;action='close_exploration_shop'
                xy=[p['actions']['close_shop'][i]*SIZE[i]/p['size'][i] for i in range(2)]
                return self.execute(o,action,xy,now)
            # The normal shop viewport does not yet show IV. One guarded drag
            # reveals it; no III product action is borrowed from the dungeon loop.
            return self.reveal_product(o,now)
        elif s=='exploration_running':
            if f.get('repeat_paused') and t.get('reservation_sent'):
                self.timer()['repeat']=True
            if not t.get('start_sent') and not t.get('settle_only') and not t.get('probe'):
                # 2026-11-25 account1 (다에): a claim begun from a completion marker opened an
                # exploration that was still running (5:56 left) and this branch kept the window
                # open on every frame until the account paused (exploration_transition_unverified,
                # also 22:15 / 00:01 / 00:13). A running window is answered like a time check:
                # read the timer, record it and fold the window.
                LOG.warning('%s exploration still running (opened for %s); reading timer and closing',
                            w.id, t.get('phase') or 'check')
                t['probe']=True;self.save()
            if 'remaining_seconds' not in f and (not t.get('start_sent') or t.get('reservation_sent')):
                # 2026-11-12 user: show the remaining time. A run the bot did not
                # start has no start time; read the window's timer once (OCR) and
                # keep that reading for the second confirming frame.
                # 2026-11-12 18:32 account1: read 0.8 s after the tap, while the
                # window was still sliding in, and failed; the same window read
                # 7:28:51 a second later. Retry on later frames (max 3, ~6 s).
                if not t.get('remaining_read') and t.get('remaining_attempts',0)<3:
                    if time.time()-t.get('remaining_last_at',0)>=1.0:
                        t['remaining_attempts']=t.get('remaining_attempts',0)+1;t['remaining_last_at']=time.time()
                        t['remaining_read']=self.read_remaining(w.last_image) or {}
                        t['remaining_read_at']=time.time();self.save()
                    if not t.get('remaining_read') and t['remaining_attempts']<3:
                        return True     # keep the window open; read again on a settled frame
                f={**f,**(t.get('remaining_read') or {})}
            due=None
            if 'remaining_seconds' in f:due=time.time()+f['remaining_seconds']
            elif t.get('start_sent'):due=t.get('start_at',time.time())+8*3600
            if not t.get('timer_recorded'):
                # Record once per opened window; the next frame only confirms the fold.
                if 'remaining_seconds' in f:
                    self.set_timer(running=True,remaining=int(f['remaining_seconds']),
                                   read_at=t.get('remaining_read_at',time.time()),source='ocr')
                elif t.get('start_sent'):
                    self.set_timer(running=True,remaining=8*3600,read_at=t.get('start_at',time.time()),
                                   source='start',repeat=bool(f.get('repeat_paused')))
                else:
                    old=self.timer()
                    self.set_timer(running=True,remaining=old.get('remaining') if old.get('running') else None,
                                   read_at=old.get('read_at',0),source='ocr_failed',ocr_failed_at=time.time())
                t['timer_recorded']=True
            if t.get('request_id'):
                if t.get('start_sent'):
                    done='탐색 8시간 시작'+(' (연속전투 끝나면 시작 · 예약)' if t.get('reservation_sent') or f.get('repeat_paused') else '')
                elif 'remaining_seconds' in f:
                    left=int(f['remaining_seconds'])//60
                    done=f'탐색 이미 진행 중 · 약 {left//60}시간 {left%60}분 남음'
                else:done='탐색 이미 진행 중 (남은 시간 판독 실패)'
                self.finish_request('succeeded',done)
            t.update(phase='exit',running=True,next_due=due);self.save()
            action='fold_exploration_running';xy=f['xy']
        if action:
            t.pop('unknown_since',None)
            return self.execute(o,action,xy,now,financial)
        if t.get('purchase_sent') and t.get('operation_kind')=='purchase':
            if time.time()-t.get('purchase_at',time.time())>30:return self.pause('exploration_purchase_unverified')
        elif t.get('start_sent'):
            if time.time()-t.get('start_at',time.time())>180:return self.pause('exploration_start_unverified')
        else:
            t.setdefault('unknown_since',time.time());self.save()
            if (s=='dungeon_home' and time.time()-t['unknown_since']>60 and not t.get('operation')
                    and not w.operation and not w.store.unresolved(w.id)):
                # 2026-11-10 21:12-21:15 account1: the claim task waited on a
                # village with no completed-exploration marker (the next run was
                # already going), then paused and also blocked a 6-wing arena
                # drain. Release the village and look again later.
                t.update(enabled=False,finished=time.time(),retry_after=time.time()+600,
                         released_reason='no_complete_marker_on_home')
                t.pop('unknown_since',None);self.save()
                LOG.warning('%s exploration released: no completed marker on the village for 60 s',w.id)
                # 2026-12-02 17:50 옥절·다에: the user had restarted the exploration by hand; a pending '탐색 8시간 시작'
                # request retried this every 10 min for its whole 6 h. No completed marker = the run is going: close it.
                if t.get('request_id') or self.pending_request():
                    self.finish_request('succeeded','탐색 진행 중으로 판단(마을에 완료 표시 없음 · 남은 시간 미확인)')
                return False
            if time.time()-t['unknown_since']>180:return self.pause('exploration_screen_unverified')
        return True

    def execute(self,o,name,xy,now,financial=None):
        w=self.w;t=self.task
        # These two nonfinancial home actions obtain targeted, fresh anchor
        # proof in ArenaCycle.tap. With paired confirmation, that capture
        # serves as the second observation without waiting for another tick.
        # 2026-12-04 21:05 옥절: the 10-minute check's 'select_battle_facility' recognized the whole village
        # (2.4~4 s) before ArenaCycle.tap and expired every time (frame older than 3 s); it now takes
        # ArenaCycle.facility_fresh (the engine's own facility proof) like the two exploration home taps.
        home_navigation=(not financial and o.state=='dungeon_home'
                         and (name in {'select_exploration_facility','open_exploration'}
                              or (name=='select_battle_facility' and o.facts.get('menu')=='basic'
                                  and bool(o.facts.get('facility_button')))))
        paired_home = (home_navigation and w.streak == 1
                       and w.cfg.get('paired_frame_confirmation') is True
                       and w.cfg.get('stable_frames') == 2)
        same=o.state==getattr(self,'last_input_state',None)
        if (w.cfg['mode']!='live' or now-self.last_input<(1.5 if same else 1.0)
                or (w.streak<2 and not paired_home)):return True
        count=self.attempts.get((o.state,name),0)
        if count>=3:return self.pause('exploration_transition_unverified')
        checked_frame=None
        if home_navigation:fresh=o
        else:
            image=w.device.capture();fresh=w.rec.recognize(image)
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return True
            checked_frame=(image,fresh)
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
        oid=None
        if financial:
            period='exploration:'+t['id'];cost=150 if financial=='purchase' else 0
            oid=w.store.begin(w.id,financial,period,cost,1,150)
            if financial=='purchase':w.store.purchase_context(oid,{'purpose':'exploration','price':150,'gain':500,'balance':fresh.facts.get('balance',t.get('shop_balance')),'energy':fresh.facts['energy']})
            t.update(operation=oid,operation_kind=financial,financial_at=time.time());w.operation=oid
        if name=='start_exploration_eight_hours':t.update(start_sent=True,start_at=time.time())
        if name=='check_exploration_reservation_today':
            t.update(reservation_checkbox_sent=True,reservation_checkbox_at=time.time())
        if name in {'confirm_exploration_reservation','cancel_exploration_reservation'}:
            t.update(reservation_sent=True,reservation_at=time.time())
        if name=='confirm_exploration_purchase':t.update(purchase_sent=True,purchase_at=time.time())
        if name=='confirm_exploration_sale_warning':t.update(warning_sent=True,warning_at=time.time())
        if name=='check_exploration_sale_warning_dont_show':
            t.update(dont_show_operation=t.get('operation'),dont_show_at=time.time())
        if name=='confirm_exploration_sale':t['sale_confirm_at']=time.time()
        self.save()
        try:sent=w.arena_cycle.tap(o,name,xy,now,checked_frame=checked_frame)
        except Exception as exc:
            from .windows_input import WindowsInputError
            no_input=isinstance(exc,WindowsInputError) and str(exc) in {'windows_user_active','windows_focus_changed','windows_geometry_changed','windows_window_obscured','windows_frame_expired','windows_fresh_capture_required','windows_emergency_stop'}
            if no_input:self.rollback(oid,name)
            raise
        if not sent:self.rollback(oid,name);return True
        if name=='confirm_exploration_purchase':
            # Today's count (daily limit) + the one purchase of an owner/game-start request is used.
            d=crystal_policy.note_exploration_purchase(w.store,w.id,t.get('request_id'))
            t['iv_bought']=time.time();self.save()     # one purchase per restart (standing permission)
            LOG.info('%s exploration IV purchase sent (%d/%d today)',w.id,d['count'],crystal_policy.EXPLORATION_DAILY_MAX)
        if name=='confirm_exploration_reservation':
            t['start_at']=time.time();self.save()
        if name=='cancel_exploration_reservation':
            t.pop('start_sent',None);t['phase']='exit';self.save()
        if name=='select_exploration_product_iv':t['product_verified']=True;self.save()
        # 2026-12-14 16:29 칸다소바: the row mark was set on the first frame of the Kairos window, where execute waits
        # for a second matching frame without tapping; the next frame saw the mark and left (kairos_target_unverified).
        if name=='select_exploration_kairos_dragon':t['dragon_row_sent']=True;self.save()
        if name=='select_exploration_eight_hours' and target_of(w.account)=='kairos_dragon8':
            t['dragon_eight_sent']=t.get('dragon_eight_sent',0)+1;self.save()
        if name=='open_exploration_sale' and t.get('operation_kind')=='sale':t['verify_selection_opened']=True;self.save()
        self.last_input=now;self.attempts[(o.state,name)]=count+1;self.last_input_state=o.state
        if hasattr(w.device,'park_pointer'):w.device.park_pointer()
        LOG.info('%s exploration action=%s phase=%s',w.id,name,t.get('phase'))
        return True

    def rollback(self,oid,name):
        if oid:
            self.w.store.finish(oid,'cancelled');self.w.operation=None
            self.task.pop('operation',None);self.task.pop('operation_kind',None)
        if name=='start_exploration_eight_hours':self.task.pop('start_sent',None)
        if name=='check_exploration_reservation_today':self.task.pop('reservation_checkbox_sent',None)
        if name in {'confirm_exploration_reservation','cancel_exploration_reservation'}:self.task.pop('reservation_sent',None)
        if name=='confirm_exploration_purchase':self.task.pop('purchase_sent',None)
        if name=='confirm_exploration_sale_warning':self.task.pop('warning_sent',None)
        self.save()

    def reveal_product(self,o,now):
        w=self.w
        if w.cfg['mode']!='live' or w.streak<2 or now-self.last_input<3:return True
        if self.attempts.get('shop_drag',0)>=2:return self.pause('exploration_product_unverified')
        if not hasattr(w.device,'drag'):return self.pause('exploration_scroll_unavailable')
        image=w.device.capture();fresh=w.rec.recognize(image)
        if (fresh.state,fresh.facts)!=(o.state,o.facts):return True
        if w.operation or w.store.unresolved(w.id) or w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
        pts=[[round(x*image.width/1000),round(y*image.height/562)] for x,y in ((840,250),(460,250))]
        w.device.drag(*pts);self.last_input=now;self.attempts['shop_drag']=self.attempts.get('shop_drag',0)+1
        if hasattr(w.device,'park_pointer'):w.device.park_pointer()
        return True
