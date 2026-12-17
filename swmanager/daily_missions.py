"""Hourly, account-local collection of already completed daily missions.

A running repeat battle is folded and restored through the existing guarded UI.
2026-12-16 (design 44 C): below score 100 the cycle also does the cheap missions (friend points, unknown-scroll
summons with mana) through mission_extras.MissionExtras; it never enters the mailbox and never pays crystals.
"""
import hashlib
import json
import logging
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from PIL import Image

LOG=logging.getLogger('swmanager')
OCR_POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix='daily-reward-ocr')
SIZE=(1000,562)


def hour_slot(wall=None,timezone='Asia/Seoul'):
    return datetime.fromtimestamp(time.time() if wall is None else wall,ZoneInfo(timezone)).strftime('%Y-%m-%dT%H')


def rune_policy(stars,grade):
    if type(stars) is not int or stars not in range(1,7):return 'unknown'
    if stars<6:return 'sell'
    if grade=='legend':return 'keep'
    return 'sell' if grade in {'normal','magic','rare','hero'} else 'unknown'


def ocr_lines(image):
    with tempfile.TemporaryDirectory(prefix='daily-reward-') as directory:
        path=Path(directory)/'reward.png';image.save(path)
        source=Path(__file__).with_name('windows_ocr.ps1').read_text(encoding='utf-8')
        command=source.replace('param([Parameter(Mandatory=$true)][string]$ImagePath)',"$ImagePath='"+str(path).replace("'","''")+"'",1)
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],
            capture_output=True,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return json.loads(result.stdout.decode('utf-8-sig')) if result.returncode==0 else []


class MissionVision:
    def __init__(self,directory):
        root=Path(directory)/'templates/daily_missions'
        self.templates={p.stem:np.asarray(Image.open(p).convert('RGB')) for p in root.glob('*.png')}
        self.jobs={}

    def locate(self,im,name,box,minimum=.90):
        if name not in self.templates:return None
        x1,y1,x2,y2=box;a=im[y1:y2,x1:x2];t=self.templates[name]
        if a.shape[0]<t.shape[0] or a.shape[1]<t.shape[1]:return None
        # Match text edges, so an empty gold button cannot count as "Receive".
        a=cv2.Canny(a,60,150);t=cv2.Canny(t,60,150)
        if np.count_nonzero(t)<15:return None
        _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_CCOEFF_NORMED))
        if score<minimum:return None
        return [x1+x+t.shape[1]//2,y1+y+t.shape[0]//2]

    def screen(self,image):
        im=np.asarray(image.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS))
        if not (self.locate(im,'daily_tab',(35,48,229,117),.82)
                and self.locate(im,'mission_progress_label',(95,139,247,183),.78)):return {}
        claims=[]
        for y in range(265,526):
            # One full search, followed by suppression, handles all visible rows.
            if y!=265:break
            region=im[265:526,808:947].copy()
            for _ in range(5):
                p=self.locate(region,'claim_word',(0,0,region.shape[1],region.shape[0]),.80)
                if not p:break
                claims.append([p[0]+808,p[1]+265]);region[max(0,p[1]-22):p[1]+23]=0
        milestone=self.locate(im,'milestone_word',(808,185,941,242),.80)
        return {'state':'daily_missions','claim':sorted(claims,key=lambda p:p[1])[0] if claims else None,
                'milestone':milestone,'close':[958,20]}

    def home_button(self,image):
        im=np.asarray(image.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS))
        return self.locate(im,'home_mission_word',(330,480,950,562),.82)

    def lines(self,image):
        # OCR only a stable reward/modal, on a separate local thread.
        im=image.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
        key=hashlib.sha256(np.asarray(im)[90:500,220:800].tobytes()).hexdigest()
        if key not in self.jobs:
            if any(not j.done() for j in self.jobs.values()):return []
            if len(self.jobs)>16:self.jobs.clear()
            self.jobs[key]=OCR_POOL.submit(ocr_lines,im)
        job=self.jobs[key]
        return job.result() if job.done() and not job.exception() else []

    def rune(self,image):
        im=np.asarray(image.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS))
        if not (self.locate(im,'rune_sell_word',(355,375,485,439),.80)
                and self.locate(im,'rune_close',(666,88,726,145),.80)):return {}
        star=im[146:164,309:373]
        mask=((star[...,0]>190)&(star[...,1]>150)&(star[...,2]<140)).astype(np.uint8)
        stats=cv2.connectedComponentsWithStats(mask)[2][1:]
        parts=[s for s in stats if 4<=s[2]<=12 and 5<=s[3]<=14 and s[4]>=18]
        stars=len(parts) if 1<=len(parts)<=6 else None
        grade='legend' if self.locate(im,'rune_legend_word',(600,143,710,190),.80) else None
        if stars==6 and grade is None:
            text=''.join(line['text'] for line in self.lines(image)).replace(' ','')
            grade=next((v for k,v in [('전설','legend'),('영웅','hero'),('희귀','rare'),('마법','magic'),('일반','normal')] if k in text),None)
        # Identity excludes the moving island and public chat behind the modal.
        identity=hashlib.sha256(im[140:370,305:690].tobytes()).hexdigest()
        return {'state':'daily_rune','stars':stars,'grade':grade,'policy':rune_policy(stars,grade),
                'identity':identity,'keep':[698,117],'sell':[420,419]}

    def sale_confirmation(self,image):
        lines=self.lines(image);text=''.join(l['text'] for l in lines).replace(' ','')
        if '판매' not in text or any(w in text for w in ('구입','구매','크리스탈','매크로','인증')):return {}
        yes=[l for l in lines if l['text'].strip()=='예']
        no=[l for l in lines if l['text'].replace(' ','') in {'아니오','아니요'}]
        if len(yes)!=1 or len(no)!=1:return {}
        ws=yes[0]['words'];x=sum(w['x']+w['width']/2 for w in ws)/len(ws);y=sum(w['y']+w['height']/2 for w in ws)/len(ws)
        if not 250<x<600 or not 200<y<510:return {}
        return {'state':'daily_rune_sale','confirm':[x,y]}


class DailyMissionCycle:
    def __init__(self,worker):
        self.w=worker;self.options=worker.cfg.get('daily_missions',{})
        self.task=worker.store.flag(worker.id,'daily_missions') or {}
        self.vision=None;self.last_input=-1e9;self.empty_frames=0
        from .mission_extras import MissionExtras
        self.extras=MissionExtras(self)

    def save(self):self.w.store.flag(self.w.id,'daily_missions',self.task)

    def finish(self):
        self.task.update(enabled=False,last_slot=self.task['slot'],finished=time.time(),phase='complete')
        self.save();self.w.expected=None
        LOG.info('%s daily missions checked: %s',self.w.id,self.task['last_slot'])

    def tap(self,kind,point,image,facts,now):
        w=self.w
        if now-self.last_input<1.2:return False
        fresh=w.device.capture()
        if kind in {'claim','milestone','close'}:verified=self.vision.screen(fresh)
        elif kind in {'keep','sell'}:verified=self.vision.rune(fresh)
        elif kind=='confirm':verified=self.vision.sale_confirmation(fresh)
        elif kind=='open':
            verified={'open':self.vision.home_button(fresh)}
            if w.rec.recognize(fresh).state!='dungeon_home':return False
        else:return False
        if not verified or verified.get(kind)!=point:return False
        if kind=='sell' and (verified.get('identity')!=facts.get('identity') or verified.get('policy')!='sell'):return False
        if kind=='keep' and verified.get('policy')!='keep':return False
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return False
        if kind=='sell':
            oid=w.store.begin(w.id,'sale',w.period())
            self.task.update(sale_oid=oid,sale_identity=verified['identity'],sale_sent=True);self.save()
        if kind=='confirm':self.task['sale_confirm_sent']=True;self.save()
        w.device.tap([round(v*fresh.size[i]/SIZE[i]) for i,v in enumerate(point)])
        self.last_input=now;w.expected=None
        self.task['phase']='closing' if kind=='close' else 'collecting'
        self.task['last_action']=kind;self.save()
        LOG.info('%s daily mission action=%s',w.id,kind)
        return True

    def tick_image(self,image,now):
        w=self.w;t=self.task
        if not self.options.get('enabled') or w.cfg['mode']!='live':return False
        slot=hour_slot(timezone=self.options.get('timezone','Asia/Seoul'))
        if not t.get('enabled') and t.get('last_slot')==slot:return False
        if not t.get('enabled') and self.extras.complete_today():return False # score 100 and last reward claimed
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return False
        world=w.world_cycle
        if world and world.active and (world.runtime.controller.budget.data.get('pending') or world.last_facts.get('stage')!='lobby'):return False
        if not t.get('sale_oid') and (w.operation or w.store.unresolved(w.id)):return False
        if self.vision is None:self.vision=MissionVision(w.rec.path.parent)
        mission=self.vision.screen(image)
        rune=self.vision.rune(image) if t.get('enabled') else {}
        if not t.get('enabled'):
            if (w.remote_ticket or w.activity.active or w.dimension_cycle.active or w.tower_cycle.active
                    or w.exploration_cycle.active or w.arena_cycle.phase):return False
            o=w.rec.recognize(image)
            world_facts=world.observe_preflight(image) if world else None
            if not mission and o.state not in {'dungeon_home','running','restart','dungeon_restart','dungeon_world','dungeon_list','dungeon_map'} and not world_facts:return False
            self.task=t={'enabled':True,'slot':slot,'started':time.time(),'phase':'route','background':o.state=='running'}
            self.empty_frames=0;self.save()
        # 2026-12-17 13:02 희옥: right after a world-arena game the '12월의 따스한 한정 패키지' shop opened; this cycle
        # owned every frame (final 'return True') so the central verified ad handler never closed it, and after 11
        # minutes the hour timed out and paused (daily_missions_unverified). A verified ad yields to that handler,
        # like the mailbox, arena, dimension and activity cycles already do (never while a rune sale is open: the
        # central handler pauses on an unresolved operation, so the sale path below keeps those frames).
        promo={}
        if not mission and not rune and not t.get('sale_oid') and image is not None:
            nav=getattr(getattr(w,'rec',None),'navigation',None)
            promo=(nav.facts(image,promotion_only=True) if nav else {}) or {}
            if promo.get('state')!='dungeon_promotion':promo={}
        limit=240+(420 if self.extras.enabled() and not self.extras.day().get('complete') else 0)
        if time.time()-t['started']>limit:
            # 2026-12-17 08:59 다에: the user's hands on the window (08:49-08:59) ran the 11-minute clock out; the task
            # kept its 08:48 start, so every resume (and the manager restart) paused again at once and the account
            # stayed stuck. Give up this hour's check (rewards stay in the mission list for the next hour); a sent
            # rune sale keeps its record and only restarts its clock so it is never repeated blindly.
            if t.get('sale_oid'):t['started']=time.time()
            else:
                # 09:22: the timeout left the mission list open, so the resume paused at once on an unknown screen.
                # The verified list's own X closes it and management goes on without a pause.
                if mission and mission.get('close') and self.tap('close',mission['close'],image,mission,now):
                    t.update(enabled=False,last_slot=t['slot'],finished=time.time(),phase='timeout')
                    self.save();LOG.warning('%s daily missions timed out; mission list closed, next hour retries',w.id)
                    return True
                if promo:
                    t.update(enabled=False,last_slot=t['slot'],finished=time.time(),phase='timeout')
                    self.save();w.expected=None
                    LOG.warning('%s daily missions timed out on an ad; it is closed, next hour retries',w.id)
                    return False
                # 13:13 희옥: a timeout on the plain village (no list, no rune, nothing open) needs no pause either;
                # normal management goes on and the next hour retries.
                if (not mission and not rune and image is not None and getattr(w,'rec',None)
                        and w.rec.recognize(image).state=='dungeon_home'):
                    t.update(enabled=False,last_slot=t['slot'],finished=time.time(),phase='timeout')
                    self.save();w.expected=None
                    LOG.warning('%s daily missions timed out on the village; next hour retries',w.id)
                    return False
                t.update(enabled=False,last_slot=t['slot'],finished=time.time(),phase='timeout')
            self.save();w.expected=None
            w.pause('daily_missions_unverified');return True
        if t.get('sale_oid'):
            if rune and rune['identity']==t['sale_identity']:
                return True # A sent sale is never blindly repeated.
            confirm=self.vision.sale_confirmation(image)
            if confirm:
                if not t.get('sale_confirm_sent'):self.tap('confirm',confirm['confirm'],image,confirm,now)
                return True
            if mission or rune:
                w.store.finish(t.pop('sale_oid'),'confirmed');t.pop('sale_identity',None);t.pop('sale_confirm_sent',None);self.save()
            else:return True
        if promo:
            if t.get('yielded_promotion')!=promo.get('overlay','generic'):
                t['yielded_promotion']=promo.get('overlay','generic');self.save()
                LOG.info('%s daily missions yield to ad close (%s)',w.id,t['yielded_promotion'])
            return False
        extra=self.extras.handle(image,now)
        if extra is not None:return extra
        if rune:
            policy=rune['policy']
            if policy in {'keep','sell'}:self.tap(policy,rune[policy],image,rune,now)
            return True
        if mission:
            w.state='daily_missions';w.observed_activity={'state':w.state,'facts':mission,'updated':time.time()}
            if mission['claim']:
                self.empty_frames=0;self.tap('claim',mission['claim'],image,mission,now)
            elif mission['milestone']:
                self.empty_frames=0;self.tap('milestone',mission['milestone'],image,mission,now)
            else:
                self.empty_frames+=1
                if self.empty_frames>=2 and not self.extras.plan(image,now):
                    self.tap('close',mission['close'],image,mission,now)
            return True
        o=w.rec.recognize(image)
        if t.get('phase')=='closing' and o.state=='dungeon_home':
            self.finish();return True # Normal management restores the folded battle.
        if o.state=='dungeon_home':
            point=self.vision.home_button(image)
            if point:self.tap('open',point,image,{},now)
            else:
                point=w.rec.arena.locate_ground(image.resize(SIZE,Image.Resampling.LANCZOS))
                if point:w.arena_cycle.tap(o,'arena_deselect',point,now)
            return True
        if o.state in {'running','finished','sold'}:
            # Existing guarded fold action does not stop the background battle.
            w.arena_cycle.tap(o,'arena_peek',[934,81],now);return True
        routes={'restart':'cancel_preparation','dungeon_restart':'cancel_preparation',
                'dungeon_world':'close_repeat_world','dungeon_list':'close_map_list','dungeon_map':'return_home_map'}
        if o.state in routes:
            name=routes[o.state];p=w.rec.profile;point=p.get('actions',{}).get(name)
            if point:w.arena_cycle.tap(o,name,[point[i]*SIZE[i]/p['size'][i] for i in range(2)],now)
            return True
        world_facts=world.observe_preflight(image) if world else None
        if world_facts and world_facts.get('stage')=='lobby':
            # Independent RTA lobby anchors must agree on a fresh frame.
            fresh=w.device.capture()
            if world.observe_preflight(fresh) and now-self.last_input>1.5:
                w.device.tap([round(950*fresh.width/1000),round(514*fresh.height/562)]);self.last_input=now
            return True
        return True
