"""Daily World Boss: game-verified remaining attempts, auto selection, I/100/30 only."""
import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from PIL import Image

from .numeric import read_energy, read_number

LOG=logging.getLogger('swmanager')
SIZE=(1000,562)


def day(wall=None):
    return datetime.fromtimestamp(time.time() if wall is None else wall,ZoneInfo('Asia/Seoul')).date().isoformat()


def clock(wall,now=None):
    """'17:58' today, '내일 00:10' tomorrow (Korea time)."""
    when=datetime.fromtimestamp(wall,ZoneInfo('Asia/Seoul'))
    prefix='' if day(wall)==day(now) else '내일 ' if when.date().toordinal()-datetime.fromtimestamp(now or time.time(),ZoneInfo('Asia/Seoul')).date().toordinal()==1 else when.strftime('%m/%d ')
    return prefix+when.strftime('%H:%M')


def remaining_seconds(text):
    """'(남은시간 00:56:43)' -> 3403. None unless a plausible h:mm:ss is read."""
    import re
    m=re.search(r'(\d{1,2})\s*[:;]\s*(\d{2})\s*[:;]\s*(\d{2})',text or '')
    if not m:return None
    h,mi,se=map(int,m.groups())
    if mi>59 or se>59:return None
    total=h*3600+mi*60+se
    return total if 0<total<=24*3600 else None


def unavailable_text(info,now=None):
    reason={'settling':'결과 정산 중','not_spawned':'출현 전','defeated':'쓰러짐(처치됨)'}.get(info.get('reason'),'도전 불가 시간')
    return f"월드보스 {reason} · {clock(info['at'],now)}부터 가능"


def next_reset(now=None):
    """Tomorrow 00:10 Korea time (retry after the World Boss 'defeated' notice when no time is shown)."""
    from datetime import timedelta
    today=datetime.fromtimestamp(now or time.time(),ZoneInfo('Asia/Seoul'))
    return (today.replace(hour=0,minute=10,second=0,microsecond=0)+timedelta(days=1)).timestamp()


DEFEATED_WORDS=('쓰러','처치되','처치했','처치 되')
NOTICE_BOX=(150,90,850,470)


def defeated_notice_of(lines):
    """OCR lines of NOTICE_BOX -> {'point','text','seconds'} when it is the 'boss fell' notice, else None."""
    text=''.join(l.get('text','') for l in lines or ())
    flat=text.replace(' ','')
    if not any(k.replace(' ','') in flat for k in DEFEATED_WORDS) or '보스' not in flat:return None
    point=[500,339]
    for line in lines:
        for word in line.get('words') or ():
            if word.get('text','').replace(' ','') in ('확인','확인)','(확인'):
                point=[round(NOTICE_BOX[0]+word['x']+word['width']/2),round(NOTICE_BOX[1]+word['y']+word['height']/2)]
    return {'point':point,'text':flat[:80],'seconds':remaining_seconds(text)}


# 2026-12-14 game update (design 20): the lobby button is now '전투하기 / 남은 횟수 N/3' with a [1회 전투]/[3회 전투]
# selector above it, and 3회 fights three decks (up to 20 each) in one entry for 30 energy (10x3). The new screens have
# no templates yet, so inside an active World Boss task they are read with Windows OCR (words, never fixed points).
UPDATE_DAY='2026-12-15'          # first day fought on the new client; 3회 unlocks after one full 3/3 day on it
LOBBY_BOX=(560,220,900,460)      # selector, its open list and the button
ENERGY_BOX=(165,6,305,42)        # top-left '323/500' (OCR)
ENERGY_DIGITS=(200,14,290,36)    # the same counter for the game-digit reader
FULL_BOX=(0,0,1000,562)
DECK_BOXES=((30,149,78,170),(30,207,78,226),(30,264,78,283))   # 3-deck preparation tabs '1 N/20' (2026-12-16)
TRIPLE_START=('3회전투',)        # '10x3 3회 전투'
SINGLE_START=('전투시작','1회전투')
REWARD_WORDS=('선택판매','선택강화','월드보스보상')


def flat(lines):
    return ''.join(l.get('text','') for l in lines or ()).replace(' ','')


def phrase_points(lines,phrase):
    """Centres (1000x562) of the shortest runs of OCR words on one line that spell phrase (spaces ignored)."""
    found=[]
    for line in lines or ():
        words=line.get('words') or []
        for j in range(len(words)):
            text=''
            for i in range(j,-1,-1):
                text=words[i]['text']+text
                if phrase in text:
                    a,b=words[i]['xy'],words[j]['xy'];point=[round((a[0]+b[0])/2),round((a[1]+b[1])/2)]
                    if not any(abs(point[0]-p[0])+abs(point[1]-p[1])<25 for p in found):found.append(point)
                    break
                if len(text)>len(phrase)+16:break
    return found


def remaining_of(text):
    m=re.search(r'남은횟수([0-3Oo])/3',text or '')
    return int(m.group(1).replace('O','0').replace('o','0')) if m else None


class WorldBossVision:
    def __init__(self,directory,bank):
        self.root=Path(directory)/'templates/world_boss';self.enabled=False;self.bank=bank
        counters=self.root/'counter-digits.json'
        extra=json.loads(counters.read_text(encoding='utf8')) if counters.exists() else {}
        self.counter_bank={k:np.asarray(list(v)+extra.get(k,[]),dtype=bool) for k,v in bank.items()}
        path=self.root/'rules.json'
        self.rules=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
        self.templates={a['file']:np.asarray(Image.open(self.root/a['file']).convert('RGB'),dtype=np.float32)
                        for r in self.rules.values() for a in r.get('anchors',[])}
        map_label=self.root/'map_label.png'
        self.map_label=np.asarray(Image.open(map_label).convert('RGB'),dtype=np.float32) if map_label.exists() else None

    def hit(self,im,a):
        x1,y1,x2,y2=a['roi'];needle=self.templates[a['file']];h,w=needle.shape[:2]
        if a.get('match')=='light_text':
            scene=np.asarray(im.crop((max(0,x1-6),max(0,y1-6),min(1000,x2+6),min(562,y2+6))),dtype=np.float32)
            ref=cv2.cvtColor(needle,cv2.COLOR_RGB2GRAY)
            seen=cv2.cvtColor(scene,cv2.COLOR_RGB2GRAY)
            return cv2.minMaxLoc(cv2.matchTemplate(seen,ref,cv2.TM_CCOEFF_NORMED))[1]>=.90
        if a.get('match') in {'gold_text','light_text'}:
            actual=np.asarray(im.crop(a['roi']),dtype=np.float32)
            def text_mask(p):
                if a['match']=='light_text':
                    return (p[:,:,0]>210)&(p[:,:,1]>190)&(p[:,:,2]>140)&(p[:,:,0]-p[:,:,1]<65)
                return (p[:,:,0]>170)&(p[:,:,1]>120)&(p[:,:,2]<p[:,:,0]*.86)
            ref,seen=text_mask(needle),text_mask(actual)
            return bool(ref.sum()>50 and np.logical_and(ref,seen).sum()/ref.sum()>=.94
                        and .75<=seen.sum()/ref.sum()<=1.5)
        scene=np.asarray(im.crop((max(0,x1-3),max(0,y1-3),min(1000,x2+3),min(562,y2+3))),dtype=np.float32)
        if scene.shape[0]<h or scene.shape[1]<w:return False
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF))
        return 1-float(np.mean(abs(scene[y:y+h,x:x+w]-needle)))/255>=a.get('threshold',.975)

    def number(self,raw,im,box,ratio=False,counter=False):
        values=[];reader=read_energy if ratio else read_number;bank=self.counter_bank if counter else self.bank
        for source,bounds in ((im,box),(raw,[round(v*raw.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])):
            crop=source.crop(bounds)
            found=[v for f in (.5,.6,.7,.8,.9,.95) if (v:=reader(crop,bank,f)) is not None]
            if len(found)<2 or len(set(found))!=1:return None
            values.append(found[0])
        return values[0] if values[0]==values[1] else None

    def facts(self,raw,im):
        if not self.enabled:return {}
        for state,r in self.rules.items():
            if not r.get('anchors') or not all(self.hit(im,a) for a in r['anchors']):continue
            if state in {'wb_purchase','wb_shop'}:
                from .tower_charge import TowerChargeVision
                labels=[(r['anchors'][-1],False)] if state=='wb_purchase' else [(r['anchors'][-2],True),(r['anchors'][-1],False)]
                if not all(TowerChargeVision.digits_match(np.asarray(im.crop(a['roi']),dtype=np.float32),
                           self.templates[a['file']],white=white) for a,white in labels):continue
            # 2026-12-14 game update: the new lobby ('전투하기 / 남은 횟수 N/3') is the same screen; 'as' keeps its name.
            facts=dict(r.get('facts',{}));facts['state']=r.get('as',state)
            for key,box in r.get('numbers',{}).items():
                value=self.number(raw,im,box,ratio=key in {'energy','selected_count'},counter=key in {'remaining','selected_count'})
                if value is not None:facts[key]=value
            if facts['state']=='wb_preparation':facts['selected_verified']=type(facts.get('selected_count')) is int and 1<=facts['selected_count']<=20
            return facts
        if self.map_label is not None:
            scene=np.asarray(im.crop((0,120,1000,480)),dtype=np.float32);needle=self.map_label;h,w=needle.shape[:2]
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF))
            if 1-float(np.mean(abs(scene[y:y+h,x:x+w]-needle)))/255>=.97:
                return {'state':'wb_map','boss_xy':[round(x+w/2),round(y+120-20)],'close_xy':[947,520]}
        return {}


class WorldBossCycle:
    def __init__(self,worker):
        self.w=worker;self.task=worker.store.flag(worker.id,'world_boss_task') or {}
        self.callback=None;self.last_input=-1e9;self.attempts={}

    @property
    def active(self):return bool(self.task.get('enabled'))

    def save(self):self.w.store.flag(self.w.id,'world_boss_task',self.task)

    # User 2026-12-04: "월보는 2시간에한번 했는지 체크". Not yet 3/3 today -> try again 2 hours after the
    # last automatic/game-start attempt. Entry stops a running repeat (design 20), so it waits for a gap
    # (idle village or the result of a finished 30-run batch); after an hour without a gap it goes anyway.
    CHECK_SECONDS=7200
    GAP_WAIT_SECONDS=3600
    CHECK_FLAG='world_boss_check_at'

    def check_due(self,wall=None):
        wall=time.time() if wall is None else wall
        return wall-float(self.w.store.flag(self.w.id,self.CHECK_FLAG) or 0)>=self.CHECK_SECONDS

    def maybe_auto(self,o,now):
        w=self.w
        if self.available_info():return False   # settling: automatic retry from the announced time
        wall=time.time()
        if (self.active or o.state not in {'dungeon_home','finished','sold','running'} or not w.store.flag(w.id,'world_boss_auto')
                or self.daily()['played']>=3 or w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
                or w.store.flag(w.id,'manual_pause') or w.operation or w.store.unresolved(w.id)
                or w.remote_ticket or w.activity.active or w.tower_cycle.active or w.dimension_cycle.active
                or w.dimension_arena.active or w.exploration_cycle.active or w.arena_cycle.phase or w.arena_cycle.request
                or w.world_cycle and (w.world_cycle.active or w.world_cycle.task.get('start_requested'))
                or wall<self.task.get('auto_retry_at',0) or not self.check_due(wall)):
            if not self.check_due(wall) or self.daily()['played']>=3:self.due_since=None
            return False
        from .morning_routine import ACTIVE
        if (w.store.flag(w.id,'morning_routine') or {}).get('phase') in ACTIVE:return False  # the game-start order owns it
        if w.cfg['mode']!='live' or w.account.get('observation_only') or w.account.get('activity_mode')=='world_arena_only':return False
        if getattr(self,'due_since',None) is None:self.due_since=wall
        f=o.facts
        battle=o.state=='running' or (o.state=='dungeon_home' and bool(f.get('battle_button')))
        gap=o.state in {'finished','sold'} or (o.state=='dungeon_home' and not battle)
        if o.state in {'finished','sold'} and getattr(w,'expected',None) not in (None,{'running'},{'finished_no_sale'}):return False
        if not gap and wall-self.due_since<self.GAP_WAIT_SECONDS:return False
        if o.state=='running' and o.facts.get('battle_supported') is not True:return False
        w.store.flag(w.id,self.CHECK_FLAG,wall);self.due_since=None
        LOG.info('%s world boss 2-hour check: %d/3 today, starting from %s%s',w.id,self.daily()['played'],o.state,
                 '' if gap else ' (no gap for an hour: the running batch ends first)')
        w.start_remote('auto-world-boss-'+w.id+'-'+day()+'-'+time.strftime('%H%M'),'world_boss',lambda *args:None)
        return True

    def read_available_at(self,image):
        if image is None:return None
        try:
            from .daily_missions import ocr_lines
            crop=image.convert('RGB').resize(SIZE).crop((300,180,700,260))
            seconds=remaining_seconds(' '.join(l.get('text','') for l in ocr_lines(crop)))
        except Exception:
            LOG.exception('%s world boss remaining time read failed',self.w.id);return None
        return time.time()+seconds if seconds else None

    def available_info(self,now=None):
        """The game said World Boss is not possible until 'at' (still in the future)."""
        info=self.w.store.flag(self.w.id,'world_boss_available_at') or {}
        return info if type(info.get('at')) in (int,float) and info['at']>(now or time.time()) else None

    def defeated_notice(self):
        """2026-12-02 user: '월드보스 쓰러짐 문구 뜰텐데 예외처리도 좀 해놔'. The notice has no template yet: read
        it with Windows OCR (at most every 4 s) and tap its 확인. The frame is kept for a template later."""
        now=time.time()
        if now-getattr(self,'notice_ocr_at',0)<2.5:return getattr(self,'notice_hit',None)
        self.notice_ocr_at=now;self.notice_hit=None
        image=getattr(self.w,'last_image',None)
        if image is None:return None
        try:
            from .daily_missions import ocr_lines
            frame=image.convert('RGB').resize(SIZE)
            self.notice_hit=defeated_notice_of(ocr_lines(frame.crop(NOTICE_BOX)))
        except Exception:
            LOG.exception('%s world boss notice read failed',self.w.id);return None
        if self.notice_hit:
            try:
                folder=Path(__file__).resolve().parents[1]/'data-runtime'/'world-boss-notice';folder.mkdir(parents=True,exist_ok=True)
                frame.save(folder/('%s-%s.png'%(self.w.id,time.strftime('%Y%m%d-%H%M%S'))))
            except OSError:pass
        return self.notice_hit

    def daily(self):
        data=self.w.store.flag(self.w.id,'world_boss_daily') or {}
        return data if data.get('day')==day() else {'day':day(),'played':0}

    def credit(self,played):
        if self.task.get('day')!=day():
            self.task['played']=min(3,max(self.task.get('played',0),played));self.save();return
        data=self.daily();data.update(played=max(data.get('played',0),min(3,played)),updated=time.time())
        self.w.store.flag(self.w.id,'world_boss_daily',data)
        if data['played']>=3 and day()>=UPDATE_DAY and not self.w.store.flag(self.w.id,'world_boss_triple_unlocked'):
            # Game: 3회 becomes selectable after one full 3/3 day on the new client.
            self.w.store.flag(self.w.id,'world_boss_triple_unlocked',{'day':day(),'at':time.time()})
        self.task['played']=data['played'];self.save()

    def start(self,cid,callback):
        w=self.w
        if self.active:raise ValueError('월드보스 요청이 이미 진행 중입니다.')
        if w.operation or w.store.unresolved(w.id):raise ValueError('미확인 구매·판매를 먼저 확인해 주세요.')
        if w.cfg['mode']!='live' or w.emergency.is_set() or w.stop.is_set():raise ValueError('현재 월드보스를 시작할 수 없습니다.')
        w.resume(allow_dungeon=True)
        self.task={'enabled':True,'id':cid,'day':day(),'phase':'entry','played':self.daily()['played'],'started':time.time()}
        self.callback=callback;self.attempts={};self.save();w.expected=None
        if hasattr(w.rec,'world_boss'):w.rec.world_boss.enabled=True

    def stop(self,cid,callback,pause=False):
        if not self.active:
            activity=self.w.activity
            if activity.active and activity.task.get('goal')=='world_boss':
                activity.task.update(enabled=False,status='cancelled',finished=time.time());activity.save()
                if activity.callback:activity.callback(activity.task['id'],'cancelled',self.w.name+': 월드보스 예약 취소')
            self.w.store.flag(self.w.id,'world_boss_auto',False)
            callback(cid,'succeeded',self.w.name+': 월드보스 진행 작업 없음');return
        self.task.update(stop_requested=True,pause_after=bool(pause));self.save()
        old=self.callback
        def finished(old_id,status,detail):
            if old:old(old_id,'cancelled',detail)
            callback(cid,'succeeded',detail)
        self.callback=finished

    def fail(self,reason):
        self.task.update(last_error=reason);self.save()
        self.w.pause(reason);return True

    def wait_number(self,key):
        t=self.task
        if t.get('number_wait_key')!=key:t.update(number_wait_key=key,number_wait_at=time.time());self.save()
        if time.time()-t.get('number_wait_at',0)>60:return self.fail('world_boss_count_unverified')
        return True

    def finish(self):
        t=self.task;w=self.w
        failed=bool(t.get('funds_wait') or t.get('unavailable'))
        t.update(enabled=False,phase='blocked' if failed else 'stopped' if t.get('stop_requested') else 'complete',finished=time.time())
        if failed:t['auto_retry_at']=t['available_at']+60 if t.get('available_at') else time.time()+1800
        # 2026-12-04 16:09 옥절: a plain 'pause' (replay collector / another session) during the 2-hour check turned the
        # daily auto off for good (also how 다에·옥절 were found off that morning). Only an explicit World Boss stop
        # turns the daily auto off; a pause stops this run, keeps the remaining count and the 2-hour check.
        if t.get('stop_requested') and not t.get('pause_after'):w.store.flag(w.id,'world_boss_auto',False)
        self.save();w.expected=None
        previous=w.store.flag(w.id,'world_boss_return_world') or {}
        world=getattr(w,'world_cycle',None)
        if (world and previous.get('batch_id') and not t.get('stop_requested') and not t.get('pause_after')
                and (world.task.get('batch_request') or {}).get('id')==previous['batch_id']
                and previous.get('day')==world.task.get('day') and not w.store.flag(w.id,'manual_pause')):
            world.task.update(enabled=True,no_more_matches=False,
                start_requested={'batch':world.task['batch_request']['limit'],'at':time.time(),
                                 'return_from_dungeon':True,'until_empty':bool(world.task['batch_request'].get('until_empty'))})
            if world.runtime:world.runtime.queue_blocked=False
            world.save()
        w.store.flag(w.id,'world_boss_return_world',False)
        detail=w.name+f": 월드보스 오늘 {self.daily()['played']}/3회 · "+(
            '크리스탈 사용 안 함 · 번개 부족 · 남은 횟수 유지' if t.get('funds_wait') and t.get('crystal_disabled') else
            '크리스탈 30개 미만 · 남은 횟수 유지' if t.get('funds_wait') else
            (unavailable_text({'at':t['available_at'],'reason':t.get('unavailable_reason','settling')})+' · 남은 횟수 유지 · 그때 자동 진행'
             if t.get('unavailable') and t.get('available_at') else
             '현재 도전 불가 · 남은 횟수 유지') if t.get('unavailable') else
            '중지 · 메인 복귀' if t.get('stop_requested') else '완료 · 메인 복귀')
        callback,self.callback=self.callback,None
        if callback:callback(t['id'],'failed' if failed else 'succeeded',detail)
        w.history.append((time.time(),detail))
        if t.get('pause_after'):w.pause('user_pause')

    def execute(self,o,name,point,now,*,purchase=False):
        w=self.w;t=self.task
        if not point or w.streak<2 or now-self.last_input<1.5:return True
        if getattr(self,'attempt_state',None)!=o.state:
            self.attempts={};self.attempt_state=o.state
        key=(o.state,name);count=self.attempts.get(key,0)
        if count>=3:return self.fail('world_boss_transition_unverified')
        # 2026-12-04 20:07 옥절: a full recognition of the village frame takes 2.4~4 s (all three profiles) and the
        # Windows input refuses a frame older than 3 s, so the '월드' entry tap expired every time (30+ minutes of
        # 'windows_frame_expired'). This navigation-only tap gets the targeted fresh home/menu proof inside
        # ArenaCycle.tap (0.03~0.07 s), like exploration's home navigation. Every other World Boss input
        # (map, lobby, preparation, start, shop, purchase) keeps the full recognition of a fresh frame.
        home_navigation=(not purchase and name=='arena_world' and o.state=='dungeon_home'
                         and o.facts.get('menu')=='basic' and o.facts.get('arena_action')=='arena_world'
                         and bool(o.facts.get('arena_xy')))
        if home_navigation:raw=fresh=None
        else:
            raw=w.device.capture();fresh=w.rec.recognize(raw)
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return True
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
        oid=None
        if purchase:
            from .crystal_policy import allowed as crystal_allowed
            if not crystal_allowed(w.cfg):return self.fail('crystal_spending_disabled')
            if t.get('operation') or t.get('purchase_sent') or w.operation or w.store.unresolved(w.id):return True
            f=fresh.facts;b=t.get('baseline') or {}
            if (not t.get('energy_detour') or not t.get('product_verified') or f.get('price')!=30
                    or f.get('gain')!=100 or f.get('product')!='I' or type(f.get('balance')) is not int
                    or f['balance']<30 or f['balance']!=b.get('balance') or type(f.get('energy')) is not int):
                return self.fail('world_boss_purchase_unverified')
            context={'purpose':'world_boss','price':30,'gain':100,'product':'I','balance':f['balance'],'energy':f['energy']}
            oid=w.store.begin(w.id,'purchase','world_boss:'+t['id']+':'+str(t.get('charges',0)),30,1,30)
            w.store.purchase_context(oid,context)
            t.update(operation=oid,purchase_sent=True,financial_at=time.time(),baseline=context)
            w.operation=oid;self.save()
        starting=name=='world_boss_start'
        if starting:
            t.update(start_pending=True,start_at=time.time(),result_credited=False,played_before_start=self.daily()['played']);self.save()
        try:sent=w.arena_cycle.tap(o,name,point,now,checked_frame=None if home_navigation else (raw,fresh))
        except Exception:
            # Unknown input outcome retains the ledger/start latch. Never replay.
            raise
        if not sent:
            if oid:
                w.store.finish(oid,'cancelled');w.operation=None
                t.pop('operation',None);t.pop('purchase_sent',None)
            if starting:t.pop('start_pending',None)
            self.save();return True
        if name=='world_boss_select_product':t['product_verified']=True
        if name=='world_boss_auto_select':t.update(auto_selected=True,auto_at=time.time())
        if name=='world_boss_open_prepare':t.update(open_prepare_at=time.time())
        if name in {'world_boss_mode_menu','world_boss_mode_pick'}:t['mode_tap_wall']=time.time()
        if name=='world_boss_cancel_prepare':t.pop('auto_selected',None);t.pop('auto_at',None)
        if name=='world_boss_close_purchase':t['done_closed']=True
        if name=='world_boss_enter':t['enter_at']=time.time()
        if starting:t['phase']='battle'
        self.last_input=now;self.attempts[key]=count+1;self.save()
        LOG.info('%s world_boss action=%s phase=%s played=%s',w.id,name,t.get('phase'),t.get('played'))
        return True

    def purchase_proof(self,o):
        t=self.task;b=t.get('baseline') or {};f=o.facts
        return (o.state=='wb_shop' and b.get('purpose')=='world_boss' and b.get('price')==30
                and b.get('gain')==100 and type(f.get('balance')) is int and type(f.get('energy')) is int
                and f['balance']==b['balance']-30 and f['energy']>=b['energy']+100)

    def restore_purchase(self):
        w=self.w;t=self.task;oid=t.get('operation')
        rows=w.store.unresolved(w.id)
        if not oid or len(rows)!=1 or rows[0][:2]!=(oid,'purchase'):return False
        context=w.store.purchase_context(oid) or {}
        if context.get('purpose')!='world_boss' or context.get('price')!=30 or context.get('gain')!=100:return False
        w.rec.world_boss.enabled=True
        first=w.rec.recognize(w.device.capture());second=w.rec.recognize(w.device.capture())
        if (first.state,first.facts)!=(second.state,second.facts):return False
        if not (self.purchase_proof(second) or second.state=='purchase_done' and second.facts.get('completed') in (True,'true','1')):return False
        if w.emergency.is_set() or w.stop.is_set():return False
        w.operation=oid;w.reason='';w.paused.clear();w.store.flag(w.id,'manual_pause',False)
        t['financial_at']=time.time();self.save();return True

    # ---- 2026-12-14 game update: new lobby, [1회 전투]/[3회 전투], 3-deck preparation (design 20) ----
    def runs(self):return 3 if self.task.get('mode')=='triple' else 1

    def ocr(self,box,scale=2):
        """Windows OCR of box (1000x562 coordinates) on the newest frame; word centres in 1000x562 coordinates."""
        image=getattr(self.w,'last_image',None)
        if image is None:return None
        try:
            from .daily_missions import ocr_lines
            raw=image.convert('RGB');sx=raw.size[0]/SIZE[0];sy=raw.size[1]/SIZE[1]
            crop=raw.crop((round(box[0]*sx),round(box[1]*sy),round(box[2]*sx),round(box[3]*sy)))
            width,height=box[2]-box[0],box[3]-box[1]
            if crop.width<scale*width:crop=crop.resize((scale*width,scale*height),Image.Resampling.LANCZOS)
            kx,ky=crop.width/width,crop.height/height
            lines=ocr_lines(crop)
        except Exception:
            LOG.exception('%s world boss OCR failed',self.w.id);return None
        out=[]
        for line in lines or ():
            words=[{'text':str(wd.get('text','')).replace(' ',''),
                    'xy':[round(box[0]+(wd['x']+wd['width']/2)/kx),round(box[1]+(wd['y']+wd['height']/2)/ky)]}
                   for wd in line.get('words') or () if wd.get('text')]
            out.append({'text':''.join(wd['text'] for wd in words),'words':words})
        return out

    def read(self,key,box,gap=1.5,scale=2):
        """Cached OCR read (at most every gap seconds) with the previous read's text for a two-frame agreement."""
        cache=self.__dict__.setdefault('ocr_cache',{});hit=cache.get(key);wall=time.time()
        if hit and wall-hit['at']<gap:return hit
        lines=self.ocr(box,scale) if scale!=2 else self.ocr(box)
        if lines is None:return None
        cache[key]={'at':wall,'lines':lines,'text':flat(lines),'previous_text':hit['text'] if hit else None}
        return cache[key]

    def lobby_read(self):
        r=self.read('lobby',LOBBY_BOX)
        if not r:return None
        value=remaining_of(r['text'])
        return {'remaining':value if value is not None and value==remaining_of(r['previous_text']) else None,
                'modes':{n:phrase_points(r['lines'],'%d회전투'%n) for n in (1,3)},'at':r['at']}

    def energy_read(self):
        """Top-left energy: the game-digit reader first (323 on the real lobby, three profiles); Windows OCR reads this
        font's 0 as '㉧', so its fallback maps zero-like glyphs."""
        image=getattr(self.w,'last_image',None);vision=getattr(getattr(self.w,'rec',None),'world_boss',None)
        if image is not None and isinstance(vision,WorldBossVision):
            try:
                raw=image.convert('RGB');value=vision.number(raw,raw.resize(SIZE,Image.Resampling.LANCZOS),list(ENERGY_DIGITS),ratio=True)
                if type(value) is int:return value
            except Exception:LOG.exception('%s world boss energy read failed',self.w.id)
        r=self.read('energy',ENERGY_BOX,gap=5)
        text=(r or {}).get('text','').translate({ord(c):'0' for c in '㉧Oo○◯〇ㅇ'})
        m=re.search(r'(\d{1,4})/(\d{3})',text)
        return int(m.group(1)) if m and int(m.group(2))>=100 else None

    def triple_wanted(self,remaining,modes):
        t=self.task;flags=self.w.store
        if remaining!=3 or t.get('force_single'):return False
        if (flags.flag(self.w.id,'world_boss_triple_off') or {}).get('day')==day():return False
        unlocked=flags.flag(self.w.id,'world_boss_triple_unlocked') or {}
        shown=[n for n in (1,3) if modes[n]]
        if shown==[3] and not unlocked:   # the game itself offers 3회
            unlocked={'day':'','at':time.time(),'seen':True};flags.flag(self.w.id,'world_boss_triple_unlocked',unlocked)
        if not unlocked or unlocked.get('day')==day():return False
        energy=self.energy_read()
        return energy is None or energy>=30   # 1회 can still use 10~29 energy

    def choose_mode(self,o,read,remaining,now):
        """'single'/'triple' when the selector shows the wanted mode (or there is none); None after an input or a wait."""
        t=self.task;modes=read['modes'];shown=[n for n in (1,3) if modes[n]]
        if not shown:return 'single'
        if read['at']<=t.get('mode_tap_wall',0)+0.8:return None      # read again after the last tap
        want=3 if self.triple_wanted(remaining,modes) else 1
        if len(shown)==2:return self.pick_mode(o,read,want,now)       # the list is open
        if shown[0]==want:
            if t.pop('mode_menu',None) is not None:self.save()
            return 'triple' if want==3 else 'single'
        tries=t.get('mode_tries',0)
        if tries>=2:
            if want==3:
                LOG.info('%s world boss: 3회 전투 not selectable, 1회 today',self.w.id)
                self.w.store.flag(self.w.id,'world_boss_triple_off',{'day':day(),'at':time.time()})
                return 'single'
            LOG.info('%s world boss: 1회 전투 could not be chosen; remaining runs kept',self.w.id)
            t.update(funds_wait=True,crystal_disabled=True,phase='return');self.save();return None
        t.update(mode_tries=tries+1,mode_menu={'want':want,'label_xy':modes[shown[0]][0],'at':time.time()});self.save()
        self.execute(o,'world_boss_mode_menu',modes[shown[0]][0],now);return None

    def pick_mode(self,o,read,want,now):
        t=self.task;label=(t.get('mode_menu') or {}).get('label_xy')
        options=[p for p in read['modes'][want] if not label or abs(p[0]-label[0])+abs(p[1]-label[1])>12] or read['modes'][want]
        t.setdefault('mode_menu',{'want':want,'at':time.time()});t['mode_menu']['at']=time.time();self.save()
        self.execute(o,'world_boss_mode_pick',options[0],now);return None

    def deck_counts(self):
        """The three 'N/20' deck tabs, each read alone (enlarged) and twice equal; None until then."""
        reads=[self.read('deck%d'%i,box,gap=1.0,scale=6) for i,box in enumerate(DECK_BOXES)]
        fix=lambda s:(s or '').translate({ord(c):'0' for c in 'Oo㉧'})
        out=[]
        for r in reads:
            if not r:return None
            seen=re.search(r'(\d{1,2})/20',fix(r['text']));before=re.search(r'(\d{1,2})/20',fix(r['previous_text']))
            if not seen or not before or seen.group(1)!=before.group(1):return None
            out.append(int(seen.group(1)))
        return out

    def triple_prep(self,o,f,now):
        """2026-12-16 08:35 다에·옥절·칸다소바: the real 3-deck preparation was unknown, and whole-screen OCR missed
        '3회 전투' and two of the three 'N/20' among the monster pictures, so all three paused at 08:38. Now a template
        rule (wb_preparation_triple, decks=3) names the screen and each deck tab is read alone."""
        t=self.task
        if t.pop('unknown_since',None) is not None:self.save()
        if t.get('start_pending'):
            if time.time()-t.get('start_at',0)>60:return self.fail('world_boss_start_unverified')
            return True
        if t.get('before_remaining',0)<=0:return self.fail('world_boss_count_unverified')
        if t.get('mode')!='triple' or t.get('force_single'):
            # 1회 wanted (energy under 30, 3회 off today, deck trouble): leave; the lobby selects 1회.
            return self.execute(o,'world_boss_cancel_prepare',f.get('close_xy'),now)
        if not t.get('auto_selected'):return self.execute(o,'world_boss_auto_select',f.get('auto_xy'),now)
        # 2026-12-16 08:47 옥절: auto_at was kept from before a restart (08:34), so the 45 s limit hit on the first
        # frame and the 3회 was cancelled. The limit counts from this process's first look at the screen too.
        seen=self.__dict__.setdefault('triple_prep_seen',time.time())
        counts=self.deck_counts()
        if counts==[0,0,0] and not t.get('auto_retry') and time.time()-t.get('auto_at',0)>8:
            t['auto_retry']=True;self.save()   # e.g. auto_selected kept over a restart before the tap landed
            return self.execute(o,'world_boss_auto_select',f.get('auto_xy'),now)
        if counts is None or not all(1<=c<=20 for c in counts):
            if time.time()-max(t.get('auto_at',0),seen)>45:
                LOG.info('%s world boss: 3-deck placement not read (%s), 1회 instead',self.w.id,counts)
                t['force_single']=True;self.save();self.__dict__.pop('triple_prep_seen',None)
                return self.execute(o,'world_boss_cancel_prepare',f.get('close_xy'),now)
            return True
        t.pop('auto_retry',None);self.__dict__.pop('triple_prep_seen',None)
        LOG.info('%s world boss 3회 preparation read: decks %s',self.w.id,counts)
        return self.execute(o,'world_boss_start',f.get('start_xy'),now)

    def ocr_prep(self,o,now):
        """The 1회/3회 preparation read by words: None unless '자동배치' and the start button are both read."""
        t=self.task;triple=t.get('mode')=='triple'
        if o.state=='wb_preparation' and o.facts.get('decks')==3:return self.triple_prep(o,o.facts,now)
        r=self.read('prep',FULL_BOX,gap=2.0)
        if not r:return None
        starts=[p for phrase in (TRIPLE_START if triple else SINGLE_START) for p in phrase_points(r['lines'],phrase)]
        auto=phrase_points(r['lines'],'자동배치') or self.find_template('wb_preparation_1.png',(560,30,1000,200))
        if not auto or not starts:return None
        if t.pop('unknown_since',None) is not None:self.save()
        if t.get('start_pending'):
            if time.time()-t.get('start_at',0)>60:return self.fail('world_boss_start_unverified')
            return True
        if t.get('before_remaining',0)<=0:return self.fail('world_boss_count_unverified')
        cancel=phrase_points(r['lines'],'전투취소')
        if triple and t.get('force_single'):
            # Leave the 3-deck screen; the lobby then selects 1회 (energy or deck trouble).
            if cancel:return self.execute(o,'world_boss_cancel_prepare',cancel[0],now)
            return self.fail('world_boss_mode_unverified')
        if not t.get('auto_selected'):return self.execute(o,'world_boss_auto_select',auto[0],now)
        counts=[int(c) for c in re.findall(r'(\d{1,2})/20',r['text'])]
        before=[int(c) for c in re.findall(r'(\d{1,2})/20',r['previous_text'] or '')]
        need=3 if triple else 1
        if not (len(counts)>=need and counts==before and all(1<=c<=20 for c in counts[:need])):
            if time.time()-t.get('auto_at',time.time())>45:
                if triple:
                    LOG.info('%s world boss: 3-deck placement not read (%s), 1회 instead',self.w.id,counts)
                    t['force_single']=True;self.save()
                    if cancel:return self.execute(o,'world_boss_cancel_prepare',cancel[0],now)
                return self.wait_number('selected')
            return True
        t.pop('number_wait_key',None);t.pop('number_wait_at',None)
        LOG.info('%s world boss %s preparation read: decks %s',self.w.id,'3회' if triple else '1회',counts[:need])
        return self.execute(o,'world_boss_start',sorted(starts,key=lambda p:(p[1],p[0]))[-1],now)

    def find_template(self,name,region,minimum=.95):
        """Centre (1000x562) of a World Boss template inside region of the newest frame. 2026-12-15 08:35 옥절: Windows
        OCR read the white '자동배치' on its dark button as '〔찬二〕', so the button is also found by its template."""
        image=getattr(self.w,'last_image',None);vision=getattr(getattr(self.w,'rec',None),'world_boss',None)
        if image is None or not isinstance(vision,WorldBossVision) or name not in vision.templates:return []
        try:
            scene=np.asarray(image.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS).crop(region),dtype=np.float32)
            needle=vision.templates[name];h,w=needle.shape[:2]
            if scene.shape[0]<h or scene.shape[1]<w:return []
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF))
            if 1-float(np.mean(abs(scene[y:y+h,x:x+w]-needle)))/255<minimum:return []
            return [[round(region[0]+x+w/2),round(region[1]+y+h/2)]]
        except Exception:
            LOG.exception('%s world boss template search failed',self.w.id);return []

    def unknown_flow(self,o,now):
        """New screens of the update without a template: only inside this flow, only by their words."""
        t=self.task;wall=time.time();menu=t.get('mode_menu')
        if menu and wall-menu.get('at',0)<30:
            read=self.lobby_read()
            if read and read['at']>t.get('mode_tap_wall',0)+0.8 and read['modes'][1] and read['modes'][3]:
                return self.pick_mode(o,read,menu.get('want',1),now) or True
            return True
        if t.get('phase')=='prepare' and wall-t.get('open_prepare_at',0)<120:
            handled=self.ocr_prep(o,now)
            if handled is not None:return handled
        if t.get('start_pending') or t.get('phase') in {'battle','reward'}:
            r=self.read('result',FULL_BOX,gap=4.0)
            if r and any(k in r['text'] for k in REWARD_WORDS):
                if t.pop('unknown_since',None) is not None:self.save()
                if t.get('start_pending') and not t.get('result_credited'):
                    self.credit(t.get('played_before_start',3-t.get('before_remaining',3))+self.runs())
                    t.update(result_credited=True,phase='reward');self.save()
                ok=phrase_points(r['lines'],'확인')
                if ok:return self.execute(o,'world_boss_claim_reward',sorted(ok,key=lambda p:p[1])[-1],now)
                return True
        return False

    def keep_unknown(self):
        """Unknown frames inside the flow are kept for templates (every 15 s, at most 80 a day per account)."""
        wall=time.time()
        if wall-getattr(self,'kept_at',0)<15:return
        self.kept_at=wall;image=getattr(self.w,'last_image',None)
        if image is None:return
        try:
            folder=Path(__file__).resolve().parents[1]/'data-runtime'/'world-boss-notice';folder.mkdir(parents=True,exist_ok=True)
            prefix='unknown-%s-%s'%(self.w.id,time.strftime('%Y%m%d'))
            if len(list(folder.glob(prefix+'-*.png')))<80:
                image.convert('RGB').save(folder/('%s-%s.png'%(prefix,time.strftime('%H%M%S'))))
        except OSError:pass

    def tick(self,o,now):
        if not self.active:return False
        w=self.w;t=self.task;s=o.state;f=o.facts
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
        if s.startswith('wb_') and t.pop('unknown_since',None) is not None:self.save()
        if s=='dungeon_promotion' or s.startswith('startup_'):return False
        if s in {'macro_test','crystal_shortage'}:return self.fail(s)
        rows=w.store.unresolved(w.id);oid=t.get('operation')
        if rows and (not oid or len(rows)!=1 or rows[0][:2]!=(oid,'purchase')):
            return self.fail('world_boss_purchase_unverified')
        if oid:
            if self.purchase_proof(o):
                w.store.finish(oid,'confirmed');w.operation=None
                t.pop('operation',None);t.pop('purchase_sent',None);t.pop('product_verified',None)
                t.update(charges=t.get('charges',0)+1,phase='close_shop',purchase_verified=True)
                self.save();return True
            if s=='purchase_done' and f.get('completed') in (True,'true','1'):
                if t.get('done_closed'):return True
                point=w.rec.profile['actions']['close_purchase']
                point=[point[i]*SIZE[i]/w.rec.profile['size'][i] for i in range(2)]
                return self.execute(o,'world_boss_close_purchase',point,now)
            if time.time()-t.get('financial_at',0)>45:return self.fail('world_boss_purchase_unverified')
            return True
        if (not s.startswith('wb_') or s=='wb_map') and s not in {'dungeon_promotion','purchase_done','dungeon_home'}:
            # 'Boss fell' notice (2026-12-02): over the map after entering, or an unknown screen in the flow.
            if (time.time()-t.get('enter_at',0)<20 or
                    (t.get('unknown_since') and time.time()-t['unknown_since']>=2)):
                hit=self.defeated_notice()
                if hit:
                    at=time.time()+hit['seconds'] if hit.get('seconds') else next_reset()
                    if t.get('unavailable_reason')!='defeated':
                        LOG.info('%s world boss defeated notice (%s) retry %s',w.id,hit['text'],clock(at))
                    t.update(unavailable=True,phase='return',available_at=at,unavailable_reason='defeated')
                    t.pop('unknown_since',None)
                    w.store.flag(w.id,'world_boss_available_at',{'at':at,'reason':'defeated','read_at':time.time(),'text':hit['text']})
                    self.save()
                    return self.execute(o,'world_boss_close_defeated',hit['point'],now)
        leaving=(t.get('phase')=='return' or t.get('stop_requested') or t['day']!=day())
        if leaving and s not in {'wb_battle','wb_result','purchase_done'}:
            t['phase']='return';self.save()
            if s=='dungeon_home':self.finish();return True
            point=(f.get('close_xy') if s.startswith('wb_') else
                   f.get('world_return_xy') or f.get('tower_back_xy') if s=='dungeon_map' else None)
            if point:return self.execute(o,'world_boss_return',point,now)
        if s=='wb_triple_notice':
            # 2026-12-16 08:26 다에·옥절: the first lobby after 3회 opened shows '월드보스 3회 전투를 이용할 수
            # 있습니다.' over a dimmed lobby (only the selector and 전투하기 lit), so the lobby was unknown and both
            # paused at 08:29 (world_boss_screen_unverified). One tap on the notice closes it. All accounts.
            if not t.get('triple_notice_at'):
                t['triple_notice_at']=time.time();self.save()
                LOG.info('%s world boss: 3회 전투 notice; closing it',w.id)
            return self.execute(o,'world_boss_close_triple_notice',f.get('close_xy'),now)
        if s=='wb_lobby':
            read=self.lobby_read() if f.get('lobby')=='v2' else None
            remaining=(read or {}).get('remaining') if f.get('lobby')=='v2' else f.get('remaining')
            if self.daily()['played']>=3:
                t['phase']='return';self.save();return True
            if type(remaining) is not int or not 0<=remaining<=3:return self.wait_number('remaining')
            t.pop('number_wait_key',None);t.pop('number_wait_at',None)
            self.credit(3-remaining)
            if t.get('start_pending') and not t.get('result_credited'):
                # Counter decrement can reconcile an interrupted result screen.
                if remaining<t.get('before_remaining',remaining):
                    t.pop('start_pending',None);t['result_credited']=True
                else:return True
            if t.get('result_credited'):
                t.pop('start_pending',None);t.pop('auto_selected',None)
            t.update(before_remaining=remaining,phase='prepare');self.save()
            if remaining==0 or self.daily()['played']>=3 or leaving:
                t['phase']='return';self.save();return True
            mode=self.choose_mode(o,read,remaining,now) if read else 'single'
            if mode is None:return True
            if t.get('mode')!=mode:
                t['mode']=mode;self.save();LOG.info('%s world boss mode %s (remaining %d)',w.id,'3회' if mode=='triple' else '1회',remaining)
            return self.execute(o,'world_boss_open_prepare',f.get('start_xy'),now)
        if s=='wb_preparation' and (t.get('mode')=='triple' or f.get('decks')==3):
            handled=self.ocr_prep(o,now)
            if handled is not None:return handled
            if time.time()-t.get('open_prepare_at',time.time())>90 and not t.get('start_pending'):
                t['force_single']=True;self.save()
                return self.execute(o,'world_boss_cancel_prepare',f.get('close_xy'),now)
            return True
        if s=='wb_preparation':
            if t.get('start_pending'):
                if time.time()-t.get('start_at',0)>60:return self.fail('world_boss_start_unverified')
                return True
            if t.get('before_remaining',0)<=0:return self.fail('world_boss_count_unverified')
            if not t.get('auto_selected'):
                return self.execute(o,'world_boss_auto_select',f.get('auto_xy'),now)
            if f.get('selected_verified') is not True:return self.wait_number('selected')
            t.pop('number_wait_key',None);t.pop('number_wait_at',None)
            return self.execute(o,'world_boss_start',f.get('start_xy'),now)
        if s=='wb_battle':
            t['phase']='battle';t.pop('unknown_since',None);self.save()
            if f.get('skip_xy'):return self.execute(o,'world_boss_skip',f['skip_xy'],now)
            return True
        if s=='wb_result':
            if t.get('start_pending') and not t.get('result_credited'):
                self.credit(t.get('played_before_start',3-t.get('before_remaining',3))+self.runs())
                t.update(result_credited=True,phase='reward');self.save()
            # A user may request this mode while their manual result is open.
            # Settle it, then read the game's remaining attempts in the lobby.
            return self.execute(o,'world_boss_reward',f.get('next_xy'),now)
        if s=='wb_reward':
            return self.execute(o,'world_boss_claim_reward',f.get('next_xy'),now)
        if s=='wb_shortage':
            from .crystal_policy import allowed as crystal_allowed
            if t.get('mode')=='triple':
                # 3회 needs 30 energy; 1회 can still use what there is. Never a crystal.
                # Back on the 3-deck screen: cancel it there, then the lobby selects 1회.
                t.update(force_single=True,phase='prepare',open_prepare_at=time.time());t.pop('start_pending',None);self.save()
                return self.execute(o,'world_boss_close_shortage',f.get('close_xy'),now)
            if not crystal_allowed(w.cfg):
                # 2026-11-24 user ("크리 안쓰도록 … 왜자꾸 30개짜리 크리 충전"): with crystals off the
                # energy shop (I/100/30) is not even opened; close the shortage popup, keep attempts.
                t.update(funds_wait=True,phase='return',crystal_disabled=True);t.pop('start_pending',None);self.save()
                return self.execute(o,'world_boss_close_shortage',f.get('close_xy'),now)
            t.update(energy_detour=True,phase='charge');t.pop('start_pending',None)
            t.pop('auto_selected',None);t.pop('purchase_verified',None);t.pop('done_closed',None)
            self.save();return self.execute(o,'world_boss_open_shop',f.get('shop_xy'),now)
        if s=='wb_shop':
            if t.get('phase')=='close_shop' or not t.get('energy_detour'):
                return self.execute(o,'world_boss_close_shop',f.get('close_xy'),now)
            if type(f.get('balance')) is not int or type(f.get('energy')) is not int:return self.wait_number('resources')
            t.pop('number_wait_key',None);t.pop('number_wait_at',None)
            from .crystal_policy import allowed as crystal_allowed
            if f['balance']<30 or not crystal_allowed(w.cfg):
                # User 2026-11-18: no crystal refill; the remaining attempts are kept.
                t.update(funds_wait=True,phase='return',crystal_disabled=not crystal_allowed(w.cfg));self.save();return True
            if (f.get('product'),f.get('gain'),f.get('price'))!=('I',100,30):return self.fail('world_boss_purchase_unverified')
            t['baseline']={'balance':f['balance'],'energy':f['energy']};self.save()
            return self.execute(o,'world_boss_select_product',f.get('product_xy'),now)
        if s=='wb_purchase':
            return self.execute(o,'world_boss_confirm_purchase',f.get('yes_xy'),now,purchase=True)
        if s=='wb_wrong_purchase':
            t.update(phase='return',unavailable=True);self.save()
            return self.execute(o,'world_boss_cancel_wrong_product',f.get('close_xy'),now)
        if s in {'wb_unavailable','wb_unavailable_regen'}:
            # 'wb_unavailable_regen': '월드 보스가 아직 나타나지 않았습니다. 남은 시간'.
            # 2026-11-19 14:48: '월드 보스 전투 결과 정산 중' notice was unknown and
            # paused account2. Close it, keep the remaining runs, retry later.
            # 2026-11-19 17:20 user: read its remaining time and tell from when
            # World Boss is possible (manager card, Kakao); retry at that time.
            t.update(unavailable=True,phase='return')
            if not t.get('available_at'):
                at=self.read_available_at(getattr(w,'last_image',None))
                if at:
                    t['available_at']=at;t['unavailable_reason']=f.get('reason','settling')
                    w.store.flag(w.id,'world_boss_available_at',{'at':at,'reason':f.get('reason','settling'),'read_at':time.time()})
                    LOG.info('%s world boss unavailable (%s) until %s',w.id,f.get('reason','settling'),clock(at))
            self.save()
            if f.get('close_xy'):return self.execute(o,'world_boss_close_notice',f['close_xy'],now)
            return True
        if s=='dungeon_home':
            if f.get('menu')=='repeat':return w.arena_cycle.tap(o,'arena_deselect',f.get('deselect_xy') or [218,420],now) or True
            return self.execute(o,'arena_world',f.get('arena_xy') or [563,508],now)
        if s in {'dungeon_map','wb_map'}:
            if f.get('boss_xy'):return self.execute(o,'world_boss_enter',f['boss_xy'],now)
        if not s.startswith('wb_') and s not in {'dungeon_home','dungeon_map','purchase_done'} and self.unknown_flow(o,now):return True
        if s.startswith('wb_'):t.pop('unknown_since',None)
        else:
            self.keep_unknown()
            # 2026-12-10 11:25 all three: the timer had started at 09:44 before a pause, crashes and restarts, so the
            # first unknown frame after resuming (the mailbox closing) paused at once. Time away from the screen is
            # not 'observing an unknown screen' (same rule as dimension, 12-02).
            now_wall=time.time()
            if now_wall-t.get('unknown_seen',0)>60:t.pop('unknown_since',None)
            t['unknown_seen']=now_wall
            t.setdefault('unknown_since',now_wall);self.save()
            # 3회 plays the chosen decks' scenes in one entry: allow longer than one 1회 battle (about 55 s).
            if now_wall-t['unknown_since']>(420 if t.get('mode')=='triple' and t.get('phase')=='battle' else 180):
                return self.fail('world_boss_screen_unverified')
        return True
