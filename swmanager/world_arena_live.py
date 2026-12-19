"""Account-scoped RTA runtime using the shared guarded device path."""
import hashlib,json,logging,re,time,uuid,subprocess,tempfile,os
import importlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo
import cv2
import numpy as np
from PIL import Image
from .world_arena import MatchJournal
from .world_arena_config import validation_accounts

LOG=logging.getLogger('swmanager')
POOL=ThreadPoolExecutor(max_workers=2,thread_name_prefix='rta-label')
FRAME_POOL=ThreadPoolExecutor(max_workers=2,thread_name_prefix='rta-evidence')
SIZE=(1000,562)

def day():return datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y-%m-%d')

def save_evidence(path,image,metadata):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    image.save(path.with_suffix('.jpg'),quality=82)
    if 'event' in metadata:
        image.save(path.with_suffix('.png'))
    path.with_suffix('.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')

def label(image):
    with tempfile.TemporaryDirectory(prefix='rta-caption-') as d:
        p=Path(d)/'caption.png';image.resize((image.width*2,image.height*2)).save(p)
        source=Path(__file__).with_name('windows_ocr.ps1').read_text(encoding='utf8')
        command=source.replace('param([Parameter(Mandatory=$true)][string]$ImagePath)',"$ImagePath='"+str(p).replace("'","''")+"'",1)
        r=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if r.returncode:return ''
        return re.sub(r'\s+','',' '.join(v['text'] for v in json.loads(r.stdout.decode('utf-8-sig'))))

class WorldVision:
    def __init__(self,directory,bank):
        self.root=Path(directory)/'templates/world_arena';self.bank=bank
        digit_path=self.root/'wings-digits.json'
        extra=json.loads(digit_path.read_text()) if digit_path.exists() else {}
        self.wings_bank={k:np.asarray(list(bank.get(k,[]))+extra.get(k,[]),dtype=bool) for k in bank.keys()|extra.keys()}
        self.spec=json.loads((self.root/'anchors.json').read_text())
        if (self.root/'notices.json').exists():self.spec.update(json.loads((self.root/'notices.json').read_text()))
        self.templates={n:np.asarray(Image.open(self.root/(n+'.png')).convert('RGB'),dtype=np.float32) for n in self.spec}
        self.candidates=[(r,c,np.asarray(Image.open(self.root/f'candidate_{r}_{c}.png').convert('RGB'),dtype=np.float32)) for r in range(2) for c in range(10)]
        source=Image.open(self.root.parents[2]/'qa-native/world-arena-20261030/pick-first.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
        self.confirm_template=cv2.Canny(np.asarray(source.crop((591,16,636,40))),60,150)
        self.jobs={};self.excluded=set()
    def hit(self,im,n):
        # The Dimension Arena update added a third lobby tab and moved the
        # selected World Arena tab; either verified title layout is accepted.
        if n=='lobby_title' and 'lobby_title_v3' in self.spec and self._hit(im,'lobby_title_v3'):return True
        # 2026-12-04 23:0x 일반전 (practice) drafts carry the title '일반전' where ranked shows '월드 아레나';
        # the rest of the draft layout is the same (docs/design/09-world-arena.md practice section).
        if n=='world_title' and 'world_title_practice' in self.spec:
            return self._hit(im,n) or self._hit(im,'world_title_practice')
        return self._hit(im,n)
    def _hit(self,im,n):
        b=self.spec[n]['roi'];a=np.asarray(im.crop(b).convert('RGB'),dtype=np.float32);t=self.templates[n]
        if n in ('world_title','world_title_practice') and getattr(self,'local_title_tolerance',False):
            x,y,x2,y2=b;region=np.asarray(im.crop((x-6,max(0,y-6),x2+6,y2+6)),np.float32)
            _,score,_,(px,py)=cv2.minMaxLoc(cv2.matchTemplate(region,t,cv2.TM_CCOEFF_NORMED))
            aligned=region[py:py+t.shape[0],px:px+t.shape[1]]
            if score>.92 and abs(aligned-t).mean()/255<.075:return True
        if n in ('defeat_word','result_world'):
            am=(a[...,0]>170)&(a[...,1]>120)&(a[...,2]<a[...,0]*.8)
            tm=(t[...,0]>170)&(t[...,1]>120)&(t[...,2]<t[...,0]*.8)
            return bool(tm.sum()>50 and np.logical_and(am,tm).sum()/tm.sum()>(.6 if n=='result_world' else .92) and am.sum()<tm.sum()*2.3)
        return 1-float(abs(cv2.GaussianBlur(a,(3,3),0)-cv2.GaussianBlur(t,(3,3),0)).mean())/255>=self.spec[n]['threshold']
    def caption(self,im,box=(300,8,570,45)):
        crop=im.crop(box);a=np.asarray(crop);mask=((a.min(2)>160)&(a.max(2)-a.min(2)<90))
        key=str(box)+hashlib.sha1(mask.tobytes()).hexdigest()
        if key not in self.jobs:
            # One current caption request, never a backlog of animated frames.
            if any(not job.done() for job in self.jobs.values()):return ''
            if len(self.jobs)>30:self.jobs={}
            self.jobs[key]=POOL.submit(label,crop)
        f=self.jobs[key]
        return f.result() if f.done() and not f.exception() else ''
    # Design 43 §7 (2026-12-14, user: "미리필요한기능 만들어놔요 스페셜리그 별20개대전은 이미 기존에도 여러번 시행한적이있어요"):
    # read-only Special League watch. Every SL_EVERY s on the idle World Arena lobby (wings read), OCR the ranked-entry button and the
    # season caption (top right, '월드 아레나 시즌 종료' today); a 'SPECIAL'/'스페셜' reading is written to
    # data-runtime/special-league/lobby-seen.json (special_league {"enabled": "auto"} turns the 20-star rule on from it)
    # and the lobby frame is saved once a day there, to fit the entry to the real screen. No input is ever sent.
    SL_BOXES=((770,222,965,285),(800,95,1000,145))
    SL_WORDS=('스페셜','SPECIAL','20성','별20')
    SL_EVERY=1800
    SL_TRIES=40
    def watch_special_league(self,im):
        try:
            now=time.time();st=self.__dict__.setdefault('sl_watch',{'at':0.0,'tries':0})
            if now-st['at']<self.SL_EVERY:return None
            texts=[self.caption(im,box) for box in self.SL_BOXES]
            st['tries']+=1
            if not all(texts) and st['tries']<self.SL_TRIES:return None     # OCR jobs still running
            st['at']=now;st['tries']=0
            seen=any(w in t.upper() for t in texts for w in self.SL_WORDS)
            folder=Path(self.__dict__.get('sl_dir') or self.root.parents[2]/'data-runtime'/'special-league')
            folder.mkdir(parents=True,exist_ok=True)
            stamp=datetime.now(ZoneInfo('Asia/Seoul'))
            with open(folder/'lobby-watch.jsonl','a',encoding='utf-8') as fh:
                fh.write(json.dumps({'at':stamp.isoformat(timespec='seconds'),'texts':texts,'seen':seen},ensure_ascii=False)+'\n')
            if seen:
                (folder/'lobby-seen.json').write_text(json.dumps({'seen_at':now,'at':stamp.isoformat(timespec='seconds'),
                                                                  'texts':texts},ensure_ascii=False),encoding='utf-8')
                shot=folder/('lobby-%s.png'%stamp.strftime('%Y%m%d'))
                if not shot.exists():im.save(shot)
            if seen!=st.get('seen'):
                st['seen']=seen
                LOG.info('스페셜 리그 로비 감시: %s %s',('보임' if seen else '안 보임'),texts)
            return seen
        except Exception:
            LOG.exception('special league lobby watch failed')
            return None
    def confirm(self,im):
        crop=np.asarray(im.crop((540,6,720,52)))
        edge=cv2.Canny(crop,60,150);_,score,_,xy=cv2.minMaxLoc(cv2.matchTemplate(edge,self.confirm_template,cv2.TM_CCOEFF_NORMED))
        if score<.63:return None
        x,y=xy[0]+540+22,xy[1]+6+12
        a=np.asarray(im.crop((x-34,y-9,x+34,y+9))).astype(int)
        gold=(a[...,0]>145)&(a[...,1]>100)&(a[...,0]>a[...,2]*1.3)
        return [x,y] if gold.mean()>.35 else None
    def facts(self,image,battle=False):
        im=image.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
        if all(n in self.spec and self.hit(im,n) for n in ('spectator_notice_body','spectator_notice_yes','spectator_notice_no')):
            return {'stage':'spectator_notice','xy':[591,374]}
        if all(n in self.spec and self.hit(im,n) for n in ('support_notice_body','support_notice_confirm')):
            return {'stage':'support_notice','xy':[588,339]}
        if all(n in self.spec and self.hit(im,n) for n in ('engraving_warning_body','engraving_warning_cancel')):
            # Readiness fault, never a generic Yes/confirm action.
            return {'stage':'engraving_warning'}
        if self.hit(im,'defeat_word') and self.hit(im,'result_world'):return {'stage':'result','result':'defeat','xy':[500,510]}
        if self.hit(im,'result_world'):
            text=self.caption(im,(300,60,710,125)).upper()
            if 'VICTORY' in text:return {'stage':'result','result':'victory','xy':[500,510]}
            if 'DRAW' in text:return {'stage':'result','result':'draw','xy':[500,510]}
            return {'stage':'result_pending'}
        if all(self.hit(im,n) for n in ('lobby_title','ranking','challenge')):
            from .numeric import _read_text
            readings=[]
            for fraction in (.65,.75,.8,.85,.9,.95):
                ratio=re.fullmatch(r'(\d{1,2})/30',_read_text(im.crop((53,532,125,551)),self.wings_bank,fraction) or '')
                if ratio and 0<=int(ratio[1])<=30:readings.append(int(ratio[1]))
            wings=readings[0] if len(readings)>=2 and len(set(readings))==1 else None
            if wings is None:
                text=self.caption(im,(53,532,125,551));ratio=re.fullmatch(r'(\d{1,2})/30',text)
                if ratio and 0<=int(ratio[1])<=30:wings=int(ratio[1])
            # Design 43 §7: after the wings read, so its OCR fallback never waits behind the watch.
            if wings is not None:self.watch_special_league(im)
            return {'stage':'lobby','wings':wings,'xy':[863,253]}
        if self.hit(im,'world_title'):
            caption=self.caption(im)
            if self.hit(im,'wait_caption'):return {'stage':'wait'}
            if '시작' in caption:return {'stage':'starting'}
            if any(v in caption for v in ('밴','제외','금지')):
                return {'stage':'ban','xy':[735,145],'confirm':self.confirm(im)}
            if '리더' in caption:return {'stage':'leader','xy':[165,145],'confirm':self.confirm(im)}
            if self.hit(im,'pick_caption') or ('몬스터' in caption and '선택' in caption and '상대방' not in caption):
                # The confirm control becomes gold only after the required
                # number of tentative selections is present.
                confirm=self.confirm(im)
                if confirm:return {'stage':'pick_confirm','xy':confirm}
                for br,bc,t in self.candidates:
                    key=f'{br}:{bc}'
                    if key in self.excluded:continue
                    for r in range(2):
                        for c in range(10):
                            x=154+84*c;y=387+82*r
                            marker=np.asarray(im.crop((x-8,y-12,x+25,y+22))).astype(int)
                            checked=(marker[...,0]>185)&(marker[...,1]>170)&(marker[...,2]<100)
                            if checked.sum()>50:continue
                            a=np.asarray(im.crop((x+17,y+22,x+57,y+50))).astype(np.float32)
                            if 1-float(abs(a-t).mean())/255>.975:return {'stage':'pick','xy':[x+36,y+36],'candidate':key}
                return {'stage':'draft_unknown','caption':caption}
            return {'stage':'draft_unknown','caption':caption}
        if battle:
            # Only a previously confirmed RTA draft authorizes this detector.
            a=np.asarray(im)
            timer=a[22:43,290:705]
            if ((timer[...,1]>120)&(timer[...,2]>100)&(timer[...,0]<120)).mean()>.15:
                return {'stage':'turn'}
            return {'stage':'battle_wait'}
        return {'stage':'unknown'}

class WorldCycle:
    """V2 bridge: the failed color-probing pilot is no longer executable.

    The screen adapter is deliberately not inferred from WorldVision's legacy
    caption/coordinate probes. Attach a validated identity-aware adapter first.
    """
    REQUIRED_FACTS=frozenset({'stage_ids','roster_ids','actor_ids','skill_readiness',
        'target_masks','controls','selection_ack','action_ack','latest_frame'})

    def __init__(self,w):
        self.w=w;self.task=w.store.flag(w.id,'world_arena_task') or {}
        self.runtime=None;self.adapter=None;self.last_facts={}
        self.preflight_vision=None
        self.evidence_number=0;self.evidence_futures=[];self.last_evidence_stage=None
        self.reload_check=0;self.adapter_revisions={}
        # 2026-12-09 design 36: another game account on this slot keeps its own results (희옥's day count untouched).
        from .game_identity import journal_path
        self.journal=MatchJournal(journal_path(w.cfg['data_dir'],getattr(w,'account',None)))
        profile=w.account.get('world_arena_profile')
        if profile:
            from .skill_catalog import SkillPlanner
            from .world_arena import Controller
            from .world_arena_adapter import WorldScreenAdapter
            root=Path(w.cfg.get('_config_path','config.json')).resolve().parent
            spec=json.loads((root/profile).read_text(encoding='utf-8'))
            if spec.get('account')!=w.id:raise ValueError('world_arena_profile_account_mismatch')
            planner=SkillPlanner.load(root/spec['catalog'])
            state=self.task.get('controller') or {}
            budget_day=self.task.get('day') or day()
            state.setdefault('budget',{'limit':30,'completed':self.journal.summary(budget_day,w.id)['played'],'pending':None,'results':[]})
            controller=Controller(w.id,spec['favorites'],data=state,planner=planner)
            vision=WorldVision(w.rec.path.parent,w.rec.energy_bank)
            adapter=WorldScreenAdapter(w.id,controller,vision,spec,root)
            self.attach_verified_adapter(controller,adapter)

    @property
    def active(self):
        if self.task.get('automation_blocked'):return False
        probe=(self.task.get('validation_probe') is True and self.task.get('validation_match_limit')==1
               and getattr(getattr(self,'adapter',None),'offline_verified',False)
               and getattr(self,'runtime',None) is not None
               and 0<=self.runtime.controller.budget.data['limit']-self.runtime.controller.budget.data['completed']<=1)
        return (self.w.id in validation_accounts(getattr(self.w,'cfg',{})) and self.task.get('enabled') is True
            and (self.task.get('live_verified') is True or probe or self.batch_authorized()) and self.task.get('runtime_revision')==2
            and getattr(self,'runtime',None) is not None and getattr(self,'adapter',None) is not None)

    def batch_authorized(self):
        batch=self.task.get('batch_request') or {}
        return (batch.get('account')==self.w.id and bool(batch.get('id'))
                and self.task.get('batch_execution')==batch['id']
                and type(batch.get('limit')) is int and 1<=batch['limit']<=30
                and type(batch.get('after_rowid')) is int and batch['after_rowid']>=0)

    def budget_summary(self):
        batch=self.task.get('batch_request') or {}
        if batch:
            if batch.get('account')!=self.w.id:raise ValueError('world_arena_request_account_mismatch')
            return self.journal.request_summary(self.w.id,batch['after_rowid'])
        return self.journal.summary(self.task.get('day') or day(),self.w.id)

    def request_batch_start(self,limit=30,until_empty=False,*,new_batch=False,practice=False):
        """Explicit user intent, separate from certification and from legacy probes.

        Only the worker may admit it from a fresh verified idle lobby. No DB
        verification flag, screen guard, stop, or unresolved action is bypassed.
        """
        if type(limit) is not int or not 1<=limit<=30:raise ValueError('월드아레나는 1~30판으로 요청하세요.')
        if not practice and self.points_target_reached():
            seen=self.task['lobby_points']
            raise ValueError(f'목표 승점 {self.points_target()} 도달(로비 {seen["points"]}점)로 이번 시즌 월드아레나를 쉽니다. '
                             'manager-config.json의 world_arena_stop_at_points를 지우거나 올리면 다시 할 수 있습니다.')
        if self.w.id not in validation_accounts(self.w.cfg):raise ValueError('월드아레나 실행 허용 계정이 아닙니다.')
        if (self.runtime is None or self.adapter is None
                or self.runtime.controller.account!=self.w.id or self.runtime.controller.planner is None
                or not self.REQUIRED_FACTS.issubset(set(self.adapter.capabilities))):
            raise ValueError('로컬 밴픽·스킬 엔진과 계정 프로필을 먼저 연결해야 합니다.')
        pending=self.task.get('start_requested') or {}
        if (pending.get('batch')==limit and bool(pending.get('until_empty'))==bool(until_empty)
                and bool(pending.get('new_batch'))==bool(new_batch) and bool(pending.get('practice'))==bool(practice)):
            return '기존 월드아레나 시작 요청을 유지합니다.'
        if (self.active and not self.task.get('no_more_matches') and not self.task.get('input_fault')
                and bool((self.task.get('batch_request') or {}).get('practice'))==bool(practice)
                and (not until_empty or (self.task.get('batch_request') or {}).get('until_empty'))):
            seen=getattr(self,'last_facts',None) or {}
            if (self.task.get('batch_request') and not self.task.get('start_requested') and self.nothing_in_flight()
                    and seen.get('verified') is not True and self.w.cfg.get('input_backend')=='mumu_direct'):
                # 2026-11-11: a repeated request while outside the arena walks back in.
                self.arm_resume_entry('월드아레나 로비로 이동할 화면을 확인 중입니다.')
                return '월드아레나 밖 화면이라 로비로 돌아가 진행 중인 요청을 이어갑니다.'
            return '진행 중인 월드아레나 요청을 이어갑니다.'
        # User 2026-11-10: a used-up day says so instead of doing something else.
        seen=self.task.get('wing_observation') or {}
        played=self.journal.summary(day(),self.w.id)['played']
        if not practice and ((seen.get('day')==day() and seen.get('remaining')==0) or played>=30):
            raise ValueError(f'오늘 월드아레나 날개를 모두 사용했습니다 (오늘 {played}판). 날개는 자정(한국 시간)에 다시 30개가 됩니다.')
        if getattr(getattr(self.w,'dimension_cycle',None),'active',False):
            from rta_local.entry import background_dimension
            background_dimension(self.w)
        activity=getattr(self.w,'activity',None)
        if activity is not None and activity.active:
            # 2026-11-11 00:43: a leftover 'pause' job (stop battle, go home) lived
            # on under a World Arena run and, after a restart, stopped it after 5
            # games. The user's newest request wins: the old job is cancelled.
            ticket=self.w.remote_ticket or {}
            if ticket.get('home_only'):self.w.finish_remote('cancelled','월드아레나 요청으로 이전 이동 작업 종료')
            activity.task.update(enabled=False,finished=time.time(),replaced_by='world_arena');activity.save()
        for slot in ('entry_pending', 'entry_promotion_pending'):
            gate = self.task.pop(slot, None)
            if gate:
                self.task.setdefault('entry_history',[]).append({**gate,'released_by':'explicit_batch_start','at':time.time()})
        self.task.update(start_requested={'batch':limit,'at':time.time(),**({'until_empty':True} if until_empty else {}),
                           **({'new_batch':True} if new_batch else {}),**({'practice':True} if practice else {})},phase='starting',
                         start_wait_reason='월드아레나 로비로 이동할 화면을 확인 중입니다.')
        self.task.pop('start_error',None);self.save()
        if practice:return '로비 확인 후 월드아레나 일반전(날개 소모 없음)을 연습으로 계속 진행합니다.'
        return '로비 확인 후 월드아레나 날개가 0개가 될 때까지 진행합니다.' if until_empty else '로컬 엔진 시작 요청을 접수했습니다. 로비 확인 후 요청당 총 30판 이내로 진행합니다.'

    def begin_batch(self,facts,limit,until_empty=False,*,new_batch=False,practice=False):
        # Recheck admission in the worker, including stop changes after the UI request.
        if self.stopped():raise ValueError('계정 일시정지 또는 긴급정지 상태입니다')
        if (facts.get('verified') is not True or facts.get('account')!=self.w.id
                or facts.get('stage')!='lobby' or type(facts.get('wings')) is not int):
            raise ValueError('월드아레나 로비 확인이 필요합니다')
        c=self.runtime.controller
        if c.budget.data.get('pending') or c.data.get('pending_action') or c.data.get('deferred_result') or self.runtime.pending:
            raise ValueError('이전 경기 또는 입력 결과를 먼저 확인해야 합니다')
        batch=self.task.get('batch_request')
        if batch and batch.get('account')!=self.w.id:raise ValueError('world_arena_request_account_mismatch')
        summary=self.budget_summary() if batch else None
        if new_batch and batch and (not self.active or self.task.get('no_more_matches')):
            batch = None
        if until_empty and (not batch or not batch.get('until_empty') or self.task.get('wing_drain_complete')):
            batch=None
        if batch and bool(batch.get('practice'))!=bool(practice):batch=None   # practice and ranked never share a request
        if batch and not practice and (self.task.get('wing_drain_complete') or
                      (not batch.get('until_empty') and summary['played']>=batch['limit'])):
            # Reopening the launcher to resume the other account must never
            # turn this completed request into another 30-match batch.
            c.budget.data.update(limit=batch['limit'],completed=summary['played'])
            self.runtime.queue_blocked=True
            self.task.update(enabled=False,no_more_matches=True,phase='request_complete',request_progress=summary)
            self.save()
            return '요청한 월드아레나 경기를 이미 완료했습니다. 추가 매칭하지 않습니다.'
        if not batch:
            batch={'id':uuid.uuid4().hex,'account':self.w.id,'limit':limit,
                   'after_rowid':self.journal.request_cursor(),'requested_at':time.time()}
            if until_empty:batch['until_empty']=True
            if practice:batch.update(practice=True,until_empty=True)
            summary=self.journal.request_summary(self.w.id,batch['after_rowid'])
        if facts['wings']<=0 and not practice:raise ValueError('월드아레나 날개가 없습니다. 충전하지 않았습니다.')
        # All old fault evidence is retained. Explicit retry is not a live/offline certificate.
        if self.task.get('automation_blocked') or self.task.get('input_fault'):
            self.task.setdefault('fault_history',[]).append({'reason':self.task.get('input_fault') or self.task.get('halt_reason'),
                'at':time.time(),'resumed_by':'explicit_local_batch','request_id':batch['id']})
        self.task.pop('input_fault',None)
        self.task.pop('wing_drain_complete',None)
        c.budget.data.update(limit=batch['limit'],completed=summary['played'],pending=None,results=[],until_empty=batch.get('until_empty') is True,
                             practice=batch.get('practice') is True)
        c.data.update(pending_action=None,acked=[],selection=None,deferred_result=None)
        self.runtime.pending=None;self.runtime.queue_blocked=False;self.runtime.stage=None
        self.runtime.last_progress=None;self.runtime.retries.clear();self.runtime.alerted=False
        self.runtime.last_frame=-1;self.runtime.unverified_since=None;self.runtime.last_owned_turn=False
        self.task.update(batch_request=batch,batch_execution=batch['id'],request_progress=summary,
                         summary=self.journal.summary(day(),self.w.id),
                         automation_blocked=False,enabled=True,no_more_matches=False,day=day(),
                         phase='running',run_daily=False,validation_probe=False,validation_match_limit=batch['limit'],
                         remaining=facts['wings'],runtime_revision=2,controller=c.data)
        self.record_wings(facts)
        self.save()
        if batch.get('practice'):return '월드아레나 일반전 연습을 시작했습니다(날개 소모 없음, 랭킹 기록 제외).'
        if batch.get('until_empty'):return '월드아레나 날개 소진을 시작했습니다.'
        return f"로컬 월드아레나 요청 {summary['played']}/{batch['limit']}판 · 픽·밴·리더·스킬·타깃 자동 처리"

    @property
    def needs_priority(self):
        return self.active and self.last_facts.get('stage') in ('pick','ban','leader','turn')

    def note_practice(self,match,result):
        """2026-12-04 practice (일반전) matches: kept out of the ranked journal; their ids are listed here so learning,
        rating and KPI tools can leave them out (data-runtime/wa-practice-matches.jsonl)."""
        try:
            with open(Path(self.w.cfg['data_dir'])/'wa-practice-matches.jsonl','a',encoding='utf-8') as fh:
                fh.write(json.dumps({'account':self.w.id,'match':match,'result':result,'day':day(),'at':time.time()},
                                    ensure_ascii=False)+'\n')
        except OSError:LOG.exception('%s practice match note failed',self.w.id)
        if result:LOG.info('%s world_arena practice result match=%s %s (not in the ranked journal)',self.w.id,match,result)

    def record_wings(self,facts):
        if (facts.get('verified') is not True or facts.get('account')!=self.w.id
                or facts.get('stage') not in {'lobby','result'}
                or type(facts.get('wings')) is not int or not 0<=facts['wings']<=30):return False
        self.task['remaining']=facts['wings']
        self.task['wing_observation']={'account':self.w.id,'serial':getattr(self.w,'account',{}).get('serial'),
            'at':time.time(),'captured_at':facts.get('captured_at'),'stage':facts['stage'],
            'remaining':facts['wings'],'session':self.task.get('wing_session'),'day':day()}
        self.task['wing_reset_pending']=False
        return True

    def save(self):self.w.store.flag(self.w.id,'world_arena_task',self.task)

    def observe_preflight(self,image):
        """Read-only lobby check; legacy probes never authorize any input."""
        if self.preflight_vision is None:
            self.preflight_vision=WorldVision(self.w.rec.path.parent,self.w.rec.energy_bank)
        facts=self.preflight_vision.facts(image)
        if facts.get('stage') not in ('lobby','support_notice','engraving_warning'):return None
        latest=self.w.store.flag(self.w.id,'world_arena_task') or {}
        if latest.get('phase')=='halted':
            self.task.update(enabled=False,live_verified=False,phase='halted',halt_reason=latest.get('halt_reason'))
        self.last_facts={**facts,'account':self.w.id,'input_verified':False}
        remaining=facts.get('wings')
        summary=self.journal.summary(day(),self.w.id)
        waiting=self.task.get('phase')=='request_waiting_wings'
        if type(remaining) is int and (self.task.get('remaining')!=remaining or self.task.get('summary')!=summary):
            phase=('request_waiting_wings' if waiting else 'halted' if self.task.get('phase')=='halted' else 'preflight')
            self.task.update(enabled=False,phase=phase,remaining=remaining,summary=summary)
            self.record_wings({**self.last_facts,'verified':True})
            self.save()
        if (waiting and self.task.get('batch_request') and self.task.get('waiting_wings_day','9999')<day()
                and type(remaining) is int and remaining>0 and not self.stopped()
                and not self.task.get('automation_blocked') and not self.task.get('input_fault')):
            current=self.facts(image,getattr(self.w.device,'last_capture_at',time.monotonic()))
            if current.get('verified') and current.get('stage')=='lobby':
                self.begin_batch(current,self.task['batch_request']['limit'])
        return self.last_facts

    def request_start(self,daily=False):
        """Persist explicit intent; the worker owns capture and mouse admission."""
        if self.task.get('automation_blocked'):raise ValueError('밴픽·전투 입력 오류가 확인되어 월드아레나 자동 매칭을 차단했습니다.')
        if self.w.id not in validation_accounts(self.w.cfg):raise ValueError('월드아레나 실행 허용 계정이 아닙니다.')
        if self.runtime is None or self.adapter is None:raise ValueError('월드아레나 프로필이 연결되지 않았습니다.')
        if daily and self.task.get('live_verified') is not True:raise ValueError('먼저 1경기를 확인해야 합니다.')
        if self.active:return '진행 중인 월드아레나 경기를 이어갑니다.'
        self.task.update(start_requested={'daily':bool(daily),'at':time.time()},phase='starting')
        self.task.pop('start_error',None);self.save()
        return '월드아레나 시작 요청을 접수했습니다. 게임 창을 확인한 뒤 매칭합니다.'

    OUTSIDE_REARM_SECONDS = 20

    def nothing_in_flight(self):
        c=self.runtime.controller
        return not (c.budget.data.get('pending') or c.data.get('pending_action')
                    or c.data.get('deferred_result') or getattr(self.runtime,'pending',None))

    def arm_resume_entry(self,reason):
        batch=self.task['batch_request']
        self.task['start_requested']={'batch':batch['limit'],'at':time.time(),
                                      **({'until_empty':True} if batch.get('until_empty') else {})}
        self.task['start_wait_reason']=reason
        self.outside_since=None;self.save()
        LOG.info('%s world_arena outside the arena; returning to the lobby (%s)',self.w.id,reason)

    def rearm_entry_when_outside(self,image,f):
        """2026-11-11 account3: a run marked active sat for minutes on a shop
        ad in the village, since only the lobby/match runtime was consulted.
        With nothing in flight, a recognizable non-arena route (popup, village,
        menu) re-enters through the same guarded lobby entry."""
        if f.get('verified') is True or f.get('stage') not in (None,'unknown'):
            self.outside_since=None;return False
        if (self.task.get('no_more_matches') or self.task.get('start_requested') or not self.task.get('batch_request')
                or self.w.cfg.get('input_backend')!='mumu_direct' or not self.nothing_in_flight()):
            self.outside_since=None;return False
        now=time.time();since=getattr(self,'outside_since',None)
        if since is None:
            self.outside_since=now;return False
        if now-since<self.OUTSIDE_REARM_SECONDS:return False
        if not hasattr(self,'lobby_entry'):
            from rta_local.entry import LobbyEntry
            self.lobby_entry=LobbyEntry(self.w)
        if not self.lobby_entry.describe(image,service=False):return False
        self.arm_resume_entry('월드아레나 밖 화면(팝업·마을)이라 로비로 돌아가 이어갑니다.')
        return True

    def process_start(self,image,now):
        request=self.task.get('start_requested')
        if not request:return False
        if self.stopped():return True
        self.w.state='world_arena_starting'
        f=self.facts(image,now);self.last_facts=f
        self.record_wings(f)
        controller=self.runtime.controller
        controller_data=getattr(controller,'data',{})
        in_flight=(controller.budget.data.get('pending') or controller_data.get('deferred_result')
                   or controller_data.get('pending_action') or getattr(self.runtime,'pending',None))
        idle_lobby=(f.get('verified') is True and f.get('account')==self.w.id and f.get('stage')=='lobby')
        if in_flight and not idle_lobby:
            pending=controller.budget.data.get('pending')
            result=controller_data.get('deferred_result')
            saved=controller_data.get('pending_action')
            awaiting=getattr(self.runtime,'pending',None)
            result_return=(pending and result and result.get('match_id')==pending['id']
                           and result.get('result') in {'victory','defeat','draw'}
                           and (not saved or (saved.get('kind')=='close_result'
                                and saved.get('token','').startswith(pending['id']+':')))
                           and (not awaiting or (awaiting[0].kind=='close_result'
                                and awaiting[0].token.startswith(pending['id']+':'))))
            # A previous-day queue whose result was never observed (no saved
            # input, no result) cannot still be a live match. Only an explicit
            # start may walk to the lobby, where it is retired before queueing.
            stale_only=self.stale_unresulted_pending() is not None
            if ((result_return or stale_only) and 'batch' in request and self.w.cfg.get('input_backend')=='mumu_direct'
                    and f.get('stage') not in {'matching','pick','opponent_pick','ban','leader','turn',
                        'turn_pending','opponent_turn','result','result_pending','engraving_warning','spectator_notice'}):
                if not hasattr(self,'lobby_entry'):
                    from rta_local.entry import LobbyEntry
                    self.lobby_entry=LobbyEntry(self.w)
                route=self.lobby_entry.describe(image,service=False)
                if route and route.get('action') in {
                        'rta_close_promotion','rta_close_wish_temple','rta_close_support_notice','rta_close_team_battle_notice',
                        'rta_deselect_village','rta_open_world','rta_open_building','rta_choose_world',
                        'rta_open_tab','rta_exit_close_shop','rta_exit_close_magic_shop'}:
                    # A known idle route can return from a manually opened menu.
                    # Its deadline starts here, after the match has finished.
                    request['at']=time.time()
                    return self.lobby_entry.tick(self,image)
            # Result-close animations can be unrecognized. Let the match
            # runtime finish its ACK and wing reconciliation before navigation.
            self.task['start_wait_reason']='진행 중인 경기 정산 후 기존 요청을 이어갑니다.'
            return False
        if f.get('verified') is not True or f.get('stage') not in ('lobby','spectator_notice'):
            if 'batch' in request and self.w.cfg.get('input_backend')=='mumu_direct':
                if not hasattr(self,'lobby_entry'):
                    from rta_local.entry import LobbyEntry
                    self.lobby_entry=LobbyEntry(self.w)
                return self.lobby_entry.tick(self,image)
            return True
        if f.get('stage')=='spectator_notice':
            from .world_arena import Action
            self.runtime.dispatch(Action('decline_spectator',False,str(f['match_id'])+':spectator_notice:no'),f)
            return True
        if f.get('stage')!='lobby':return True
        if self.reconcile_idle_result(f):return True
        if self.retire_stale_pending(f):return True
        retire=getattr(self.runtime,'retire_unaccepted_queue',None)
        if retire and self.runtime.controller.data.get('pending_action') and retire(f,now):return True
        if request.get('return_from_dungeon'):
            self.task.pop('start_requested',None)
            self.task.pop('entry_pending',None)
            self.task.pop('entry_promotion_pending',None)
            self.task.pop('start_wait_reason',None)
            self.save()
            return True
        if self.open_lobby_dungeon(image, f):return True
        try:
            if 'batch' in request:
                options = {key: True for key in ('until_empty', 'new_batch', 'practice') if request.get(key)}
                message = self.begin_batch(f,request['batch'],**options)
            else:
                message = self.request_daily_run() if request['daily'] else self.request_validation()
        except ValueError as exc:
            from .windows_input import WindowsInputError
            if isinstance(exc,WindowsInputError):raise
            if str(exc)=='월드아레나 로비 확인이 필요합니다':return True
            self.task.update(start_error=str(exc),phase='halted')
            self.task.pop('start_requested',None);self.save()
            self.w.pause('world_arena_start_rejected');return True
        self.task.pop('start_requested',None)
        self.task.pop('entry_pending',None)
        self.task.pop('entry_promotion_pending',None)
        self.task.pop('start_wait_reason',None);self.save()
        self.w.history.append((time.time(),message))
        LOG.info('%s world_arena start applied daily=%s batch=%s',self.w.id,request.get('daily',False),request.get('batch'))
        return True

    def request_validation(self):
        if self.task.get('automation_blocked'):raise ValueError('밴픽·전투 입력 오류가 확인되어 월드아레나 자동 매칭을 차단했습니다.')
        if self.w.id not in validation_accounts(self.w.cfg):
            raise ValueError('월드아레나 검증 대상으로 지정되지 않은 계정입니다')
        if (self.runtime is None or self.adapter is None
                or (self.task.get('live_verified') is not True and not getattr(self.adapter,'offline_verified',False))):
            raise ValueError('화면 식별·밴픽 확정·스킬 입력 검증이 끝나지 않아 자동 매칭을 차단했습니다. 날개는 사용하지 않았습니다.')
        if self.stopped():raise ValueError('계정 일시정지 또는 긴급정지 상태입니다')
        self.refresh_budget_day(self.runtime.controller)
        c=self.runtime.controller;saved=c.data.get('pending_action') or {}
        spectator_recovery=False
        if (self.task.get('day')==day() and c.budget.data.get('pending')
                and saved.get('kind') in ('queue','decline_spectator')):
            self.last_facts=self.fresh_facts()
            spectator_recovery=(self.last_facts.get('verified') is True
                                and self.last_facts.get('stage')=='spectator_notice'
                                and self.last_facts.get('match_id')==c.budget.data['pending']['id'])
        if (c.budget.data.get('pending') or saved or c.data.get('deferred_result') or self.runtime.pending) and not spectator_recovery:
            raise ValueError('이전 경기 또는 입력 결과를 먼저 확인해야 합니다')
        if self.task.get('input_fault'):
            # An explicit one-match retry after settlement preserves the
            # failure audit; it never silently resumes a batch of matches.
            self.task.setdefault('fault_history',[]).append({'reason':self.task.pop('input_fault'),'at':time.time()})
        if not spectator_recovery:self.last_facts=self.fresh_facts()
        if (self.last_facts.get('verified') is not True
                or (self.last_facts.get('stage')!='lobby' and not spectator_recovery)):
            raise ValueError('월드아레나 로비 확인이 필요합니다')
        played=self.journal.summary(day(),self.w.id)['played']
        self.runtime.controller.budget.data['limit']=min(30,played+1)
        self.runtime.queue_blocked=False
        self.task.update(enabled=True,no_more_matches=False,day=day(),phase='validation',validation_match_limit=1,
                         run_daily=False,
                         runtime_revision=2,validation_probe=self.task.get('live_verified') is not True,
                         controller=self.runtime.controller.data)
        self.save()
        return '이 계정으로 1경기만 검증합니다. 다른 계정은 월드아레나를 시작하지 않습니다.'

    def request_daily_run(self):
        if self.task.get('live_verified') is not True:
            raise ValueError('밴픽·리더 확정과 실제 전투 입력을 먼저 검증해야 합니다.')
        self.request_validation()
        self.runtime.controller.budget.data['limit']=30
        self.task.update(run_daily=True,validation_probe=False,validation_match_limit=30,phase='running')
        self.save()
        return '이 계정의 오늘 월드아레나 30판 한도 내에서 남은 날개를 사용합니다.'

    INTERRUPTED_MATCH_SECONDS=1800

    def retire_interrupted_match(self):
        """On an explicit stop, retire a match whose evidence stopped long ago.

        2026-11-10 account2: the PC was shut down mid-match (00:10). Its queue
        token and pending budget entry survived the reboot, so the batch stayed
        'in flight' and every arena/dungeon request waited on it forever. No
        match lasts 20 minutes; the result is unknown and is not counted.
        """
        # Before the runtime is rebuilt after a restart only the saved task holds the queue.
        if self.runtime:
            c=self.runtime.controller;budget=c.budget.data;data=c.data
            if getattr(self.runtime,'pending',None):return False
        else:
            data=self.task.get('controller') or {};budget=data.get('budget') or {}
        p=budget.get('pending')
        if not p or data.get('deferred_result'):return False
        action=data.get('pending_action')
        if action and not str(action.get('token','')).startswith(p['id']+':'):return False
        folder=Path(self.w.cfg.get('data_dir') or '.')/'world-arena-evidence'/p['id']
        stamps=[path.stat().st_mtime for path in folder.glob('*')] if folder.is_dir() else []
        # Frames keep being appended to this folder while the cycle idles, so age the
        # match by its first record: no match lasts this long.
        if not stamps or time.time()-min(stamps)<self.INTERRUPTED_MATCH_SECONDS:return False
        history=self.task.setdefault('abandoned_matches',[])
        history.append({'id':p['id'],'queued_day':p.get('queued_day'),'before':p.get('before'),
                        'reason':'interrupted_result_not_observed','at':time.time()})
        del history[:-50]
        budget['pending']=None
        if action:data['pending_action']=None
        if self.runtime:self.task.update(controller=data)
        self.save()
        LOG.warning('%s world_arena retired interrupted match=%s (started %.0f min ago); result unknown, not counted',
                    self.w.id,p['id'],(time.time()-min(stamps))/60)
        return True

    def stop_validation(self):
        # 2026-12-19 옥절 11:25: a queued start request vanished (phase=stopped) and no caller could be named.
        # Log who stops a pending start or a running batch (not the repeated no-op calls of an already stopped one).
        if self.task.get('start_requested') or (self.task.get('enabled') and not self.task.get('no_more_matches')):
            try:  # diagnostics only: never let the log line break the stop
                import traceback
                callers=' <- '.join(f'{Path(fr.filename).name}:{fr.lineno} {fr.name}' for fr in traceback.extract_stack(limit=5)[-2::-1])
                LOG.info('%s world_arena stop_validation (start_requested=%s enabled=%s) by %s',
                         getattr(getattr(self,'w',None),'id',None),
                         bool(self.task.get('start_requested')),bool(self.task.get('enabled')),callers)
            except Exception:
                pass
        self.retire_interrupted_match()
        self.task.pop('start_requested',None)
        if self.runtime:self.runtime.queue_blocked=True
        self.task['preparing']=False
        self.task['no_more_matches']=True
        controller=self.runtime.controller if self.runtime else None
        data=getattr(controller,'data',{})
        inflight=bool(controller and (controller.budget.data.get('pending') or data.get('pending_action')
                      or data.get('deferred_result') or getattr(self.runtime,'pending',None)))
        if not inflight:
            self.task.update(enabled=False,phase='stopped')
        self.save()
        return '새 매칭을 차단했습니다. 진행 중인 경기가 있으면 해당 경기까지만 처리합니다.'

    def leave_for_activity(self,image,now):
        """Leave a verified idle RTA lobby for an explicitly requested normal job."""
        # 2026-11-22: every refusal names its reason (leave_block) for the caller's log.
        self.leave_block=None
        if not self.runtime or not self.adapter:
            self.leave_block='no_runtime';return False
        c=self.runtime.controller
        for name,value in (('budget_pending',c.budget.data.get('pending')),('pending_action',c.data.get('pending_action')),
                           ('deferred_result',c.data.get('deferred_result')),('runtime_pending',getattr(self.runtime,'pending',None))):
            if value:
                self.leave_block=name;return False
        if self.stopped() or self.w.operation or self.w.store.unresolved(self.w.id):
            self.leave_block='stopped_or_operation';return False
        f=self.facts(image,now)
        if f.get('verified') is not True or f.get('stage') not in ('lobby','spectator_notice'):
            self.leave_block='lobby_unverified:%s:%s'%(f.get('verified'),f.get('stage'));return False
        # A verified World lobby cannot contain an unfinished normal Arena fight.
        # Retire its pre-World context so regeneration cannot strand the next list.
        arena=getattr(self.w,'arena_cycle',None)
        if arena is not None and getattr(arena,'pending_start',False):
            arena.pending_start=arena.auto_clicked=arena.reward_clicked=False
            arena.prebattle_wings=None
            arena.save_context()
        if now-getattr(self,'leave_input_at',float('-inf'))<1:return True
        from .world_arena import Action
        kind='decline_spectator' if f['stage']=='spectator_notice' else 'leave_world_arena'
        value=False if kind=='decline_spectator' else None
        self.runtime.dispatch(Action(kind,value,str(f['match_id'])+':'+kind),f)
        self.leave_input_at=now
        return True

    def can_service_dungeon(self, *, allow_result_ack=False):
        self.service_block = self.dungeon_service_block(allow_result_ack=allow_result_ack)
        return self.service_block is None

    def dungeon_service_block(self, *, allow_result_ack=False):
        """None when a completed dungeon may be serviced now, else the first blocking reason."""
        w = self.w
        account = getattr(w, 'account', {})
        request = self.task.get('start_requested') or {}
        dimension = getattr(getattr(w,'dimension_cycle',None),'task',{}) or {}
        dimension_settled = (dimension.get('phase')=='exited' and not dimension.get('enabled')
                             and dimension.get('sale_verified') is True)
        checks = (('world_arena_only', account.get('activity_mode') == 'world_arena_only'),
                  ('observation_only', account.get('observation_only')),
                  ('sale_conditions_unconfirmed', not account.get('sale_conditions_confirmed')),
                  ('service_in_progress', self.task.get('dungeon_service')),
                  ('returning_from_dungeon', request.get('return_from_dungeon')),
                  ('retry_cooldown', time.time() < self.task.get('dungeon_service_retry_at', 0)),
                  ('dimension_left_running', not dimension_settled and time.time() < self.task.get('dimension_badge_ignored_until', 0)),
                  ('remote_ticket', getattr(w, 'remote_ticket', None)),
                  ('activity_active', getattr(getattr(w, 'activity', None), 'active', False)),
                  ('no_runtime', not self.runtime),
                  ('no_batch', not ('batch' in request or
                       (self.task.get('batch_request') and not self.task.get('no_more_matches')))))
        for reason, blocked in checks:
            if blocked:return reason
        c = self.runtime.controller
        awaiting = self.runtime.pending
        if awaiting and not (allow_result_ack and awaiting[0].kind == 'close_result'):
            return 'awaiting_'+str(awaiting[0].kind)
        if w.operation:return 'operation'
        if w.store.unresolved(w.id):return 'unresolved_operation'
        if self.stopped():return 'stopped'
        if allow_result_ack and self.only_result_settlement():
            # The finished match only needs its result ACK / wing settlement.
            # The caller blocks the next queue so the dungeon can be serviced.
            return None
        if c.budget.data.get('pending'):return 'match_pending'
        if c.data.get('pending_action'):return 'input_'+str(c.data['pending_action'].get('kind'))
        if c.data.get('deferred_result'):return 'result_settling'
        return None

    def log_blocked_badge(self, image, f):
        """Diagnostics: a visible completion badge that could not be serviced."""
        if f.get('verified') is not True or f.get('stage') != 'lobby':return
        now = time.time()
        if now - getattr(self, 'blocked_badge_logged', 0) < 60:return
        if now - getattr(self, 'blocked_badge_checked', 0) < 5:return
        self.blocked_badge_checked = now
        if not self.dungeon_complete_badge(image):return
        self.blocked_badge_logged = now
        LOG.warning('%s world_arena dungeon badge visible but service blocked: %s',
                    self.w.id, self.dungeon_service_block(allow_result_ack=True))

    def only_result_settlement(self):
        """True when the only in-flight item is closing/settling an already finished match."""
        c = self.runtime.controller
        p = c.budget.data.get('pending'); a = c.data.get('pending_action'); d = c.data.get('deferred_result')
        if not (p or a or d):return False
        if a and (a.get('kind') != 'close_result'
                  or (p and not str(a.get('token', '')).startswith(str(p.get('id')) + ':'))):
            return False
        if p and not (d and d.get('match_id') == p.get('id')) and not a:
            return False  # a queued or live match, not a finished one
        if d and p and d.get('match_id') != p.get('id'):
            return False
        return True

    def start_dungeon_service(self, phase, *, origin='entry'):
        batch=self.task.get('batch_request') or {}
        self.task['dungeon_service'] = {'phase': phase, 'at': time.time(),'origin':origin,
            'world_batch_id':batch.get('id'),'until_empty':bool(batch.get('until_empty'))}
        self.w.expected = None
        self.save()
        LOG.info('%s world_arena pausing new matching for completed dungeon', self.w.id)

    LOBBY_BADGE_THRESHOLD = .80
    LOBBY_BADGE_ROI = (5, 30, 90, 420)

    def lobby_badge(self, scaled):
        """Masked match of the RTA-lobby completion badge (animated art behind it).

        2026-11-08 lobby frames: present .834-.982, absent .713-.766.
        """
        if not hasattr(self, 'lobby_badge_template'):
            path = Path(__file__).resolve().parents[1]/'profiles/templates/world_arena/lobby_dungeon_badge.png'
            if not path.exists():
                self.lobby_badge_template = None
            else:
                t = np.asarray(Image.open(path).convert('RGB'), np.float32); h, w = t.shape[:2]
                yy, xx = np.mgrid[:h, :w]; r = min(h, w)/2-1.5
                m = (((yy-(h-1)/2)**2+(xx-(w-1)/2)**2) <= r*r).astype(np.float32)
                self.lobby_badge_template = (t, np.repeat(m[..., None], 3, 2))
        if not self.lobby_badge_template:return None
        t, mask = self.lobby_badge_template; h, w = t.shape[:2]
        # 2026-11-13: the 'SWC2026' banner pushed the badge from y~218 down to
        # y~299; the old y<280 search never saw it (77 lobby frames ignored).
        from .completion_badge import locate, ROI
        return locate(scaled, ROI)

    def dungeon_complete_badge(self, image):
        tower = getattr(getattr(self.w, 'rec', None), 'tower', None)
        if tower:
            scaled = image.resize((1000,562),Image.Resampling.LANCZOS)
            found = self.lobby_badge(scaled)
            if found:return found
            # The three-tab RTA lobby adds an SWC icon above the badge (now
            # y~204-232) and monster art behind it: present .92, absent <=.73.
            from .completion_badge import ROI
            return tower.locate(scaled, 'repeat_complete', ROI, .90)
        return None

    def open_lobby_dungeon(self, image, facts):
        if (facts.get('verified') is not True or facts.get('stage') != 'lobby'
                or not facts.get('wings') or not self.can_service_dungeon()):
            return False
        point = self.dungeon_complete_badge(image)
        if not point:
            return False
        fresh = self.w.device.capture()
        live = self.facts(fresh, time.monotonic())
        checked = self.dungeon_complete_badge(fresh)
        if (live.get('verified') is True and live.get('stage') == 'lobby'
                and live.get('match_id') == facts.get('match_id') and live.get('wings') == facts.get('wings')
                and checked and max(abs(a-b) for a,b in zip(point,checked)) <= 3
                and self.can_service_dungeon()):
            x,y,width,height = checked
            self.start_dungeon_service('opening',origin='world_lobby')
            self.tap((round((x+width/2)*fresh.width/1000),round((y+height/2)*fresh.height/562)))
        return True

    def finish_dungeon_service(self, *, lobby_verified=False):
        service = self.task.pop('dungeon_service',None)
        if service is None:return
        self.task['dungeon_service_retry_at'] = time.time() + 120
        if self.task.get('start_requested'):
            self.task['start_requested']['at'] += max(0,time.time()-service['at'])
        elif self.active and not self.task.get('no_more_matches'):
            if lobby_verified and service.get('origin')=='world_lobby':
                self.runtime.queue_blocked=False
                self.task['phase']='lobby'
                LOG.info('%s world_arena inline dungeon complete; same lobby and batch retained',self.w.id)
            else:
                self.task['start_requested'] = {'batch':self.task['batch_request']['limit'],
                    'at':time.time(),'return_from_dungeon':True,
                    **({'until_empty':True} if self.task['batch_request'].get('until_empty') else {})}
        self.w.expected = None
        self.save()
        LOG.info('%s world_arena completed dungeon service; checking lobby', self.w.id)

    def hold_stopped_queue(self,f,now):
        """Retire a stopped queue only after a stable, verified idle lobby."""
        c=self.runtime.controller;p=c.budget.data.get('pending');a=c.data.get('pending_action') or {}
        if not (self.task.get('no_more_matches') and p and a.get('kind')=='queue'
                and a.get('token') in (p['id']+':queue',p['id']+':queue_after_spectator')
                and f.get('verified') is True and f.get('stage')=='lobby' and f.get('match_id')==p['id']
                and f.get('wings')==p['before'] and not c.data.get('deferred_result')):
            self.idle_queue_check=None;return False
        previous=getattr(self,'idle_queue_check',None)
        if previous is None or previous[0]!=p['id']:self.idle_queue_check=(p['id'],now);return True
        if now-previous[1]<3:return True
        self.task.setdefault('cancelled_queues',[]).append({'id':p['id'],'reason':'stopped_verified_idle_lobby','at':time.time()})
        c.budget.data['pending']=None;c.data['pending_action']=None
        self.runtime.pending=None;self.runtime.queue_blocked=True
        self.task.update(enabled=False,phase='stopped',controller=c.data);self.save()
        return True

    def refresh_budget_day(self,controller):
        """Roll an idle session forward without discarding uncertain inputs."""
        today=day();previous=self.task.get('day')
        if not previous or previous==today:return
        if self.task.get('batch_request'):
            # A request budget is not a calendar-day budget. Keep pending IDs,
            # completed results, limit, and stop/fault state through midnight.
            # 2026-12-04 23:17: practice (일반전) results never enter the ranked journal (wa-practice-matches.jsonl),
            # so their count is not compared with it (the first practice restart failed the whole manager here).
            if (controller.budget.data.get('practice') is not True
                    and controller.budget.data['completed']!=self.budget_summary()['played']):
                raise ValueError('world_arena_budget_history_mismatch')
            pending=controller.budget.data.get('pending')
            if pending:pending.setdefault('queued_day',previous)
            self.task.update(day=today,summary=self.journal.summary(today,self.w.id),
                             remaining=None,wing_reset_pending=True,wing_reset_from=previous)
            self.save();return
        if controller.budget.data['completed']!=self.journal.summary(previous,self.w.id)['played']:
            raise ValueError('world_arena_budget_history_mismatch')
        runtime=getattr(self,'runtime',None)
        unresolved=(controller.budget.data.get('pending') or controller.data.get('pending_action')
                    or controller.data.get('deferred_result') or (runtime and runtime.pending))
        # Neither a restart nor midnight authorizes another match.
        self.task.update(enabled=False,validation_probe=False,run_daily=False,no_more_matches=True,
                         controller=controller.data)
        if runtime:runtime.queue_blocked=True
        if unresolved:
            self.task.update(phase='halted',halt_reason='world_arena_day_changed_unresolved')
        else:
            summary=self.journal.summary(today,self.w.id)
            controller.budget.data.update(limit=30,completed=summary['played'],pending=None,results=[])
            controller.data.update(pending_action=None,acked=[],selection=None,deferred_result=None)
            self.task.update(day=today,summary=summary,remaining=None,phase='preflight',validation_match_limit=0)
            LOG.info('%s world_arena budget day advanced %s -> %s; matching remains stopped',self.w.id,previous,today)
        self.save()

    def attach_verified_adapter(self,controller,adapter):
        from .world_arena_runtime import LocalRunner,GuardedDispatcher
        if (controller.account!=self.w.id or controller.planner is None
            or not self.REQUIRED_FACTS.issubset(set(adapter.capabilities))):
            raise ValueError('world_arena_adapter_incomplete')
        self.refresh_budget_day(controller)
        budget_day=self.task.get('day') or day()
        played=self.budget_summary()['played']
        if controller.budget.data['completed']!=played and controller.budget.data.get('practice') is not True:
            settled=not (controller.budget.data.get('pending') or controller.data.get('pending_action')
                         or controller.data.get('deferred_result'))
            if not settled:
                raise ValueError('world_arena_budget_history_mismatch')
            # 2026-11-26: a state reset left a stale batch count (다에 30 vs journal 0) and the whole
            # manager failed to start. Nothing is in flight, so the journal is the truth.
            LOG.warning('%s world_arena budget realigned to journal %s -> %s (no match in flight)',
                        self.w.id,controller.budget.data['completed'],played)
            controller.budget.data.update(completed=played,results=[])
            self.task['controller']=controller.data;self.save()
        self.adapter=adapter
        try:adapter.start_banner_watch(getattr(self.w,'device',None))   # design 29 B
        except Exception:LOG.exception('%s banner watch attach failed',self.w.id)
        dispatcher=GuardedDispatcher(self.fresh_facts,self.tap,time.monotonic,self.stopped)
        dispatcher.reaim=self.reaim_target
        # 2026-11-30 01:30 (user: 밧줄 10% 미만): a verified planning frame < 0.3 s old is the skill/target check frame.
        try:
            from rta_local.weights import w as _w
            dispatcher.fast_age=float(_w('rta.fast_dispatch_age',.3))
        except Exception:
            dispatcher.fast_age=.3
        # 2026-11-30 17:35: fast path only while the device still holds the input frame of its latest capture
        device=getattr(self.w,'device',None)
        if device is not None and hasattr(device,'frame'):
            dispatcher.input_ready=lambda d=device:getattr(d,'frame',None) is not None
        self.runtime=LocalRunner(controller,dispatcher,self.on_stall,self.persist_queue)
        # Attaching does not enable matching or certify the adapter.

    def reaim_target(self,fresh):
        """2026-11-21: catalog target of the current selection on the pre-tap frame."""
        from .world_arena import catalog_decision
        c=self.runtime.controller if self.runtime else None
        selection=(c.data.get('selection') or {}) if c else {}
        sid=selection.get('skill_id')
        if c is None or c.planner is None or sid is None:return None
        if selection.get('token')!=str(fresh.get('match_id'))+':'+str(fresh.get('stage_id')):return None
        f=dict(fresh)
        focus=c.data.get('focus_fire')
        if isinstance(focus,dict) and focus.get('match_id')==f.get('match_id'):
            from rta_local.policy import target_traits
            f['target_context']={**focus,'traits':target_traits()}
        decision=catalog_decision(c.planner,f,sid)
        return decision.target_id if decision else None

    POINTS_READ_SECONDS = 15
    POINTS_CONFIRM_SECONDS = 2

    def points_target(self):
        """Per-account `world_arena_stop_at_points` (manager-config.json), or None.

        2026-12-06 user ("옥절계정 심판자3단계까지 … 2주후에 시즌종료"): the score is a ±10 random walk at our
        ~50% win rate, so the one certain lever is to stop matching the moment the lobby shows the target
        (docs/okjeol/punisher3-goal-20261206.md). Only accounts with the key are affected."""
        t=(getattr(self.w,'account',None) or {}).get('world_arena_stop_at_points')
        return t if type(t) is int and t>0 else None

    def points_target_reached(self):
        target=self.points_target();seen=self.task.get('lobby_points') or {}
        return target is not None and type(seen.get('points')) is int and seen['points']>=target

    POINTS_STEP_LIMIT = 60

    def check_points_target(self,image,f):
        """Read our lobby score before a queue; at/above the target end the run like a completed request.

        Windows OCR misreads about 1 lobby in 20 (12-06 replay: 929 read as 1929, 949 as 929), so a read only counts
        when it is within POINTS_STEP_LIMIT of the last accepted read (one match moves the score by ~10). A read
        that breaks continuity is kept as 'suspect' and becomes the new baseline only when the next lobby visit
        agrees with it. At/above the target the queue is held and a second read POINTS_CONFIRM_SECONDS later must
        agree before the run stops."""
        target=self.points_target()
        if (target is None or f.get('stage')!='lobby' or f.get('verified') is not True
                or self.task.get('no_more_matches') or not self.task.get('enabled')):
            return False
        c=self.runtime.controller
        if c.budget.practice() or c.budget.data.get('pending') or c.data.get('pending_action') or c.data.get('deferred_result'):
            return False
        now=time.time();confirm=getattr(self,'points_confirm',None)
        if confirm is None and now-getattr(self,'points_read_at',0)<self.POINTS_READ_SECONDS:return False
        if confirm is not None and now-confirm['at']<self.POINTS_CONFIRM_SECONDS:return True
        self.points_read_at=now
        try:
            # 2026-12-06 20:15 옥절 1030 (rank 21412) was read as 30 / 1412 by Windows OCR on every visit: past 1000
            # the leading '1' dropped, so 1200 would read 200 and never stop. Points now come from the digit
            # templates wa_audit.rating uses (holdout 340/340); OCR is only a fallback below 1800 ('1'+icon misread).
            from .arena_tier import read_lobby
            from wa_audit.rating import points_by_template
            points=points_by_template(image)
            rank=None
            if points is None:
                points,rank=read_lobby(image)
                if type(points) is int and points>=1800:points=None
        except Exception:
            LOG.exception('%s world_arena lobby points read failed',self.w.id);self.points_confirm=None;return False
        if type(points) is not int:
            self.points_confirm=None;return False
        near=lambda a,b:abs(a-b)<=self.POINTS_STEP_LIMIT
        base=(self.task.get('lobby_points') or {}).get('points')
        if confirm is None:
            suspect=(self.task.get('lobby_points_suspect') or {}).get('points')
            if type(base) is int and not near(points,base):
                if type(suspect) is int and near(points,suspect) and now-self.task['lobby_points_suspect']['at']>=self.POINTS_READ_SECONDS:
                    LOG.info('%s world_arena lobby points baseline %s -> %s (two visits agree)',self.w.id,base,points)
                    # A re-seeded baseline never stops a run on the same read; the next visit must continue it.
                    self.task.pop('lobby_points_suspect',None)
                    self.task['lobby_points']={'points':points,'rank':rank,'at':now}
                    return False
                else:
                    self.task['lobby_points_suspect']={'points':points,'rank':rank,'at':now}
                    LOG.info('%s world_arena lobby points %s ignored (last %s)',self.w.id,points,base)
                    return False
            self.task.pop('lobby_points_suspect',None)
            self.task['lobby_points']={'points':points,'rank':rank,'at':now}
            LOG.info('%s world_arena lobby points %s rank %s (target %s)',self.w.id,points,rank,target)
            if points<target or (type(base) is not int and points>target+150):
                # Without a baseline only a plausible value (not 1929 for 929) may start the confirmation.
                return False
            self.points_confirm={'at':now,'points':points}
            LOG.info('%s world_arena lobby points %s >= target %s; confirming before stopping',self.w.id,points,target)
            return True
        self.points_confirm=None
        if not near(points,confirm['points']) or points<target:
            LOG.info('%s world_arena lobby points confirm %s disagrees with %s; matching continues',
                     self.w.id,points,confirm['points'])
            return False
        self.task.update(enabled=False,no_more_matches=True,phase='request_complete',target_points_reached=
                         {'points':points,'rank':rank,'target':target,'at':now})
        self.runtime.queue_blocked=True;self.save()
        LOG.warning('%s world_arena target points reached (%s >= %s, rank %s); no more matches this season',
                    self.w.id,points,target,rank)
        return True

    def stopped(self):
        w=self.w
        return (w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
            or bool(w.store.flag(w.id,'manual_pause')))

    def facts(self,image,captured_at):
        f=self.adapter.describe(image,captured_at)
        if f.get('account')!=self.w.id:raise ValueError('world_arena_wrong_account')
        if f.get('size')!=list(image.size):raise ValueError('world_arena_adapter_size_mismatch')
        return f

    def fresh_facts(self):
        image=self.w.device.capture()
        captured_at=time.monotonic()
        return self.facts(image,captured_at)

    def tap(self,point):
        if self.stopped():return False
        coordinator=getattr(self.w.device,'coordinator',None)
        if coordinator:coordinator.prioritize(self.w.id,seconds=.2)
        self.w.device.tap(tuple(round(v) for v in point))
        return True

    def drag_pool(self,start,end):
        """One instance-bound MuMu gesture; no Windows pointer fallback."""
        w=self.w;device=w.device
        if self.stopped():return False
        if (w.id!='account2' or w.cfg.get('input_backend')!='mumu_direct'
                or getattr(device,'serial',None)!=w.account.get('serial')
                or not callable(getattr(device,'drag',None))):return False
        # ManagerDevice.drag retains its fresh-frame, serial, STOP/F8,
        # uncertainty and per-device transaction checks. It sends 180 ms
        # touchscreen swipe and never repeats an uncertain gesture.
        if self.stopped():return False
        sent=device.drag(tuple(round(v) for v in start),tuple(round(v) for v in end)) is True
        if sent:
            arm=getattr(self.adapter,'arm_pool_alignment',None)
            proof=getattr(self.runtime.dispatch,'last_checked_facts',None) or {}
            if callable(arm):arm('right' if end[0]<start[0] else 'left',proof,time.monotonic())
        return sent

    def persist_queue(self,data):
        if self.stopped():return False
        if data.get('budget',{}).get('pending'):
            data['budget']['pending'].setdefault('queued_day',day())
        self.task['controller']=data
        self.save()
        return True

    def restore_queued_day(self):
        p=self.runtime.controller.budget.data.get('pending')
        if not p or p.get('queued_day') or not re.fullmatch(r'[a-f0-9]{32}',p['id']):return
        data=self.w.cfg.get('data_dir')
        if not data:return
        folder=Path(data)/'world-arena-evidence'/p['id']
        for path in sorted(folder.glob('[0-9]*.json')):
            try:d=json.loads(path.read_text(encoding='utf8'))
            except (OSError,ValueError):continue
            if (d.get('account')==self.w.id and d.get('stage')=='lobby'
                    and (d.get('action') or {}).get('kind')=='queue' and type(d.get('at')) in (int,float)
                    and 0<d['at']<=time.time()):
                p['queued_day']=datetime.fromtimestamp(d['at'],ZoneInfo('Asia/Seoul')).strftime('%Y-%m-%d')
                p['queued_day_source']='local_verified_queue_evidence';return

    def stale_unresulted_pending(self):
        """Return a previous-day pending match that has no result and no input in flight."""
        c=self.runtime.controller;p=c.budget.data.get('pending')
        if (not p or c.data.get('deferred_result') or c.data.get('pending_action')
                or getattr(self.runtime,'pending',None)):return None
        queued=p.get('queued_day')
        return p if queued and queued<day() else None

    def retire_stale_pending(self,f):
        """Clear a stale previous-day queue from a verified idle lobby (audited, never counted)."""
        p=self.stale_unresulted_pending()
        if (p is None or f.get('account')!=self.w.id or f.get('verified') is not True
                or f.get('stage')!='lobby' or type(f.get('wings')) is not int):return False
        c=self.runtime.controller
        history=self.task.setdefault('abandoned_matches',[])
        history.append({'id':p['id'],'queued_day':p.get('queued_day'),'before':p.get('before'),
                        'wings':f['wings'],'reason':'previous_day_result_not_observed','at':time.time()})
        del history[:-50]
        c.budget.data['pending']=None
        self.task.update(controller=c.data);self.save()
        LOG.warning('%s world_arena retired stale pending match=%s queued_day=%s; result unknown, not counted',
                    self.w.id,p['id'],p.get('queued_day'))
        return True

    def reconcile_idle_result(self,f):
        c=self.runtime.controller;p=c.budget.data.get('pending');result=c.data.get('deferred_result')
        if (not p or not result or result.get('match_id')!=p['id'] or f.get('account')!=self.w.id
                or f.get('verified') is not True or f.get('stage')!='lobby' or type(f.get('wings')) is not int):return False
        self.restore_queued_day();queued=p.get('queued_day')
        after=c.budget.wings_after(p)
        reset=queued if queued and queued<day() and f['wings'] in (29,30) and f['wings']!=after and not c.budget.practice() else None
        if f['wings']!=after and not reset:return False
        if c.budget.practice():self.note_practice(p['id'],result['result'])
        else:self.journal.record(p['id'],self.w.id,day(),result['result'],p['before'],f['wings'],reset_from_day=reset)
        c.budget.settle(p['id'],f['wings'],result['result'],reset,day() if reset else None)
        c.data['deferred_result']=None
        saved=c.data.get('pending_action')
        if saved and saved.get('token','').startswith(p['id']+':'):c.acknowledge(saved['token'],True)
        if self.runtime.pending and self.runtime.pending[0].token.startswith(p['id']+':'):self.runtime.pending=None
        if reset:self.task.setdefault('wing_reset_results',[]).append({'account':self.w.id,'match_id':p['id'],
            'queued_day':queued,'day':day(),'before':p['before'],'after':f['wings']})
        self.task.update(summary=self.journal.summary(day(),self.w.id),controller=c.data)
        if self.task.get('batch_request'):self.task['request_progress']=self.budget_summary()
        self.save();return True

    def retire_unread_result(self,f):
        """2026-11-23 12:36 account3: a result screen that was never read (DRAW) left the
        match pending; later matches ran on top of it and every restart restored it. A
        verified idle lobby whose wings are already below the match's count means that
        match ended unseen: retire it (result unknown, not counted) so the next can start."""
        c=self.runtime.controller;p=c.budget.data.get('pending')
        if (not p or c.data.get('pending_action') or getattr(self.runtime,'pending',None)
                or f.get('account')!=self.w.id or f.get('verified') is not True or f.get('stage')!='lobby'
                or type(f.get('wings')) is not int or type(p.get('before')) is not int or f['wings']>=p['before']):
            return False
        seen=getattr(self,'_unread_lobby',None)
        if not seen or seen[0]!=p['id']:
            self._unread_lobby=(p['id'],time.monotonic());return False
        if time.monotonic()-seen[1]<8:return False        # a stable idle lobby, not a passing frame
        result=c.data.get('deferred_result')
        if result and result.get('match_id')==p['id'] and result.get('result') in ('victory','defeat','draw'):
            return False                                   # reconcile_idle_result settles it
        history=self.task.setdefault('abandoned_matches',[])
        history.append({'id':p['id'],'queued_day':p.get('queued_day'),'before':p['before'],'after':f['wings'],
                        'reason':'result_not_read','at':time.time()})
        del history[:-50]
        c.budget.data['pending']=None;c.data['deferred_result']=None
        self.runtime.queue_blocked=bool(self.task.get('no_more_matches'))
        self.task.update(controller=c.data,remaining=f['wings']);self.save()
        self._unread_lobby=None
        LOG.warning('%s world_arena retired match=%s: result screen not read (wings %s -> %s); not counted',
                    self.w.id,p['id'],p['before'],f['wings'])
        return True

    def on_stall(self,event):
        match=self.last_facts.get('match_id','unknown')
        captured=self.last_facts.get('captured_at');observed=time.monotonic()
        evidence_event={**event,'primary_frame_age_seconds':
            round(observed-captured,4) if type(captured) in (int,float) else None,
            'primary_frame_age_limit':self.runtime.MAX_FRAME_AGE}
        if self.w.last_image is not None:
            path=Path(self.w.cfg['data_dir'])/'world-arena-evidence'/str(match)/('stall-'+str(time.time_ns()))
            FRAME_POOL.submit(save_evidence,path,self.w.last_image.copy(),
                              {'event':evidence_event,'frame':self.last_facts,'controller':self.runtime.controller.data})
        # User policy: a missed/unacknowledged input (even one that loses the
        # match) is recorded only. The runtime keeps this match's queue block
        # until a settled idle lobby, then later matches keep spending wings.
        history=self.task.setdefault('fault_history',[])
        history.append({'reason':event['reason'],'match_id':match,'stage':self.last_facts.get('stage'),
                        'at':time.time(),'continued':True})
        del history[:-100]
        self.task['last_stall']=history[-1]
        self.stall_release=True
        self.save()
        LOG.warning('%s world_arena stalled=%s match=%s; logged only, matching continues',
                    self.w.id,event['reason'],match)
        # Keep processing the current match; never silently pause its turns.

    def release_stall_block(self,f):
        """Reopen matchmaking after a logged stall once the match fully settled."""
        if not getattr(self,'stall_release',False) or self.task.get('no_more_matches'):return
        c=self.runtime.controller
        if (f.get('verified') is True and f.get('stage')=='lobby' and f.get('account')==self.w.id
                and not self.runtime.pending and not c.data.get('pending_action')
                and not c.data.get('deferred_result') and not c.budget.data.get('pending')):
            self.stall_release=False
            self.runtime.queue_blocked=False;self.runtime.alerted=False
            LOG.info('%s world_arena settled after logged stall; resuming matches',self.w.id)

    DENSE_PERIOD=1.0          # s between periodic battle frames in dense mode
    DENSE_HEAD,DENSE_TAIL=600,300
    DENSE_STAGES=('turn','turn_pending','animation')

    def dense_log(self):
        """2026-11-30 17:20 (user: 오늘자 로그 더 촘촘하게 수집해서 특이사항 수정): data-runtime/WA_DENSE_LOG holding
        today's date (KST) turns on one battle frame per second (half size) with larger caps; it expires by itself the
        next day. 'always' keeps it on. Read at most every 30 s."""
        now=time.monotonic()
        if now-getattr(self,'_dense_checked',-99)>30:
            self._dense_checked=now
            try:
                text=(Path(self.w.cfg.get('data_dir') or '.')/'WA_DENSE_LOG').read_text(encoding='utf-8').strip()
            except OSError:
                text=''
            today=datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y-%m-%d')
            self._dense_on=text in (today,'always')
        return getattr(self,'_dense_on',False)

    def record_frame_evidence(self,image,f,action):
        stage_key=(f.get('match_id'),f.get('stage'),f.get('stage_id'))
        dense=self.dense_log()
        periodic=False
        attempt=getattr(self.runtime.dispatch,'last_attempt',None)
        new_attempt=bool(attempt and attempt.get('sequence')!=getattr(self,'last_evidence_guard_attempt',None))
        failed_attempt=new_attempt and attempt.get('outcome') in ('rejected','uncertain','error')
        reward_signature=None
        if f.get('stage')=='result':
            try:
                from .honor_rewards import reward_crops
                crops=reward_crops(image)
                if crops:reward_signature=(f.get('match_id'),hashlib.sha1(crops[1].tobytes()).hexdigest())
            except Exception:LOG.exception('%s result reward evidence check failed',self.w.id)
        new_reward=reward_signature is not None and reward_signature!=getattr(self,'last_reward_evidence',None)
        if action is None and stage_key==self.last_evidence_stage and not failed_attempt and not new_reward:
            # dense mode: battle frames between our actions too (enemy turns, effects), once per DENSE_PERIOD
            # 'animation' is the enemy turn / effect stage (17:25: 845 of the recent frames in one match)
            if not (dense and f.get('stage') in self.DENSE_STAGES and f.get('match_id')
                    and time.monotonic()-getattr(self,'last_periodic_evidence',-99)>=self.DENSE_PERIOD):return
            periodic=True
        if dense and f.get('stage') in self.DENSE_STAGES:self.last_periodic_evidence=time.monotonic()
        self.evidence_futures=[job for job in self.evidence_futures if not job.done()]
        if len(self.evidence_futures)<2:
            self.evidence_number+=1
            # Preserve the opening 128 events, then a bounded rolling tail.
            # A long match's final turns must not vanish behind the opening cap.
            head,tail=(self.DENSE_HEAD,self.DENSE_TAIL) if dense else (128,64)
            name=(f'{self.evidence_number:04d}' if self.evidence_number<=head or f.get('stage') in ('lobby','result')
                  else f'tail-{(self.evidence_number-head-1)%tail:03d}')
            path=Path(self.w.cfg['data_dir'])/'world-arena-evidence'/str(f.get('match_id'))/name
            pending=self.runtime.pending
            metadata={'account':self.w.id,'stage':f.get('stage'),'stage_id':f.get('stage_id'),
                      'at':time.time(),'sequence':self.evidence_number,
                      'action':None if action is None else {'kind':action.kind,'value':action.value},
                      'runtime_metrics':dict(self.runtime.metrics),'adapter_metrics':dict(self.adapter.metrics),
                      'recent_frames':list(self.adapter.last_frames),'frame':dict(f),
                      'pending_input':None if not pending else {'kind':pending[0].kind,'value':pending[0].value,
                          'token':pending[0].token,'sent_at':pending[1],'stage':pending[2],
                          'first_sent_at':getattr(self.runtime,'pending_target_started',None) if pending[0].kind=='target' else pending[1]},
                      'selection':(dict(self.runtime.controller.data['selection'])
                                   if self.runtime.controller.data.get('selection') else None),
                      'focus_fire':(dict(self.runtime.controller.data['focus_fire'])
                                    if self.runtime.controller.data.get('focus_fire') else None),
                      'acked_tail':self.runtime.controller.data.get('acked',[])[-8:],
                      # These are the input guard's newer facts, not the saved
                      # image's pixels. Preserve their independent timestamp.
                      'dispatch_frame':(getattr(self.runtime.dispatch,'last_dispatched_facts',None)
                                        if action is not None else None),
                      'guard_attempt':dict(attempt) if new_attempt else None,
                      'policy_evidence':{key:f[key] for key in (
                          'own','opponent','monster_ids','remaining','selected_ban',
                          'selected_leader','enemies','selected_skill') if key in f}}
            if reward_signature:
                metadata['honor_reward_visible']=True
                self.last_reward_evidence=reward_signature
            metadata['periodic']=periodic
            shot=image.resize((image.width//2,image.height//2)) if periodic else image.copy()
            self.evidence_futures.append(FRAME_POOL.submit(save_evidence,path,shot,metadata))
            if new_attempt:self.last_evidence_guard_attempt=attempt['sequence']
        self.last_evidence_stage=stage_key

    def reload_validation_adapter(self,now):
        if not self.task.get('hot_reload') or now<self.reload_check:return
        self.reload_check=now+.5
        from . import world_arena,world_arena_runtime,world_arena_screen,world_arena_adapter
        modules=(world_arena,world_arena_runtime,world_arena_screen,world_arena_adapter)
        revisions={m.__name__:Path(m.__file__).stat().st_mtime_ns for m in modules}
        if revisions==self.adapter_revisions:return
        try:
            for module in modules:importlib.reload(module)
            # Preserve the current match, turn IDs and pending input ACKs.
            self.runtime.controller.__class__=world_arena.Controller
            self.runtime.controller.budget.__class__=world_arena.WingBudget
            self.runtime.__class__=world_arena_runtime.LocalRunner
            self.runtime.dispatch.__class__=world_arena_runtime.GuardedDispatcher
            self.adapter.__class__=world_arena_adapter.WorldScreenAdapter
            self.adapter.panel.__class__=world_arena_screen.SkillPanel
            self.adapter.targets.__class__=world_arena_screen.ArrowTargets
            self.adapter.roster_cache.clear()
            profile=self.w.account.get('world_arena_profile')
            if profile:
                root=Path(self.w.cfg.get('_config_path','config.json')).resolve().parent
                spec=json.loads((root/profile).read_text(encoding='utf-8'))
                if spec.get('account')!=self.w.id or spec['favorites']!=self.adapter.favorites:
                    raise ValueError('world_arena_hot_reload_roster_changed')
                self.adapter.profile['allow_incomplete_engraving']=spec.get('allow_incomplete_engraving') is True
                self.adapter.portraits={identity:cv2.GaussianBlur(np.asarray(Image.open(root/path).convert('RGB').resize((100,100)),np.float32),(3,3),0)
                                       for identity,path in spec['portraits'].items()}
            self.adapter_revisions=revisions
            LOG.info('%s world_arena adapter updated without restarting its match',self.w.id)
        except Exception:
            LOG.exception('%s world_arena adapter update rejected; keeping current match state',self.w.id)

    STRAY_CLOSE_INTERVAL=2.0

    def close_stray_screen(self,image,f,now):
        """Leave a screen the loop never opens on purpose (e.g. monster management)."""
        if f.get('verified') is True or f.get('stage') not in (None,'unknown'):return False
        if now-getattr(self,'last_stray_close',float('-inf'))<self.STRAY_CLOSE_INTERVAL:return False
        try:
            from .stray_screens import detect
            found=detect(image)
        except Exception:
            LOG.exception('%s stray screen check failed',self.w.id);return False
        if not found:return False
        self.last_stray_close=now
        # The device accepts input only against a frame it just captured.
        fresh=self.w.device.capture()
        found=detect(fresh)
        if not found:return False
        screen,point=found
        try:
            if not self.tap(point):return False
        except Exception as exc:
            # Only guards that reject before touch-down are retried later;
            # emergency stop and uncertain input keep their normal handling.
            if str(exc) not in {'windows_frame_expired','windows_fresh_capture_required','windows_user_active',
                                'windows_focus_changed','windows_window_obscured','windows_geometry_changed'}:raise
            LOG.warning('%s world_arena stray screen=%s close rejected: %s',self.w.id,screen,exc)
            return True
        LOG.warning('%s world_arena closed stray screen=%s at=%s',self.w.id,screen,point)
        history=self.task.setdefault('stray_screens',[])
        history.append({'screen':screen,'match_id':f.get('match_id'),'at':time.time()})
        del history[:-50]
        self.save()
        return True

    def note_turn_latency(self,f,action,describe_s,stamp):
        """2026-11-29 (user: 매 턴 1초 안에 공격 스킬): own-turn latency from the first 'turn' frame
        (its capture time) to the skill and the target input. One log line per own turn."""
        t=self.__dict__.setdefault('turn_latency',{'t0':None})
        now=time.monotonic();st=f.get('stage')
        if action is None:
            if st=='turn':
                if t['t0'] is None:
                    t.update(t0=stamp if isinstance(stamp,(int,float)) else now,frames=0,describe=0.0,dmax=0.0,skill=None)
                t['frames']+=1;t['describe']+=describe_s;t['dmax']=max(t['dmax'],describe_s)
            elif st not in ('turn_pending',) and t['t0'] is not None and st in ('opponent_turn','result','animation'):
                t['t0']=None
            return
        if t['t0'] is None:return
        if action.kind=='skill':t['skill']=now-t['t0']
        elif action.kind=='target':
            LOG.info('%s turn latency ms skill=%s target=%d frames=%d describe_sum=%d describe_max=%d value=%s',self.w.id,
                     '-' if t['skill'] is None else int(t['skill']*1000),int((now-t['t0'])*1000),t['frames'],
                     int(t['describe']*1000),int(t['dmax']*1000),action.value)
            t['t0']=None

    def tick(self,image,now):
        if not self.active:return False
        w=self.w
        if w.cfg['mode']!='live' or self.stopped():return True
        if self.task.get('no_more_matches') and self.retire_interrupted_match():
            # A stop was already requested (e.g. before a restart); finish it now.
            self.stop_validation();return True
        # 2026-11-30 18:45 (game maintenance 18:00~18:20 cut both accounts' matches; they sat in the village waiting for
        # those results until 18:42 although the resume came at 18:21): the interrupted-match check ran only on an
        # explicit stop. It now also runs every 60 s during a batch; it retires a match only when no input is in
        # flight and its first evidence is >= 30 min old (no match lasts that long), so the batch queues again.
        if now-getattr(self,'_interrupt_checked',-1e9)>=60:
            self._interrupt_checked=now
            if self.retire_interrupted_match():return True
        self.reload_validation_adapter(now)
        if self.task.get('day')!=day():
            if self.task.get('batch_request'):self.refresh_budget_day(self.runtime.controller)
            else:w.pause('world_arena_day_changed');return True
        if (w.operation or w.store.unresolved(w.id)) and hasattr(w,'retire_stale_sale_for_entry'):
            w.retire_stale_sale_for_entry()
        if w.operation or w.store.unresolved(w.id):w.pause('world_arena_unresolved_operation');return True
        stamp=(getattr(w.device,'last_capture_at',None)
               if w.cfg.get('input_backend')=='mumu_direct' else None)
        # 2026-11-26 stale_frame (design 03): the engine runs siege / mailbox / daily checks on the frame
        # before this tick (~0.2 s), so frames reached describe ~0.25 s old (runtime limit 0.25 s). A frame
        # older than 0.12 s here is replaced by a fresh capture (renderer read: tens of ms).
        age=(time.monotonic()-stamp) if isinstance(stamp,(int,float)) else None
        recaptured=False
        if age is not None and age>.12 and hasattr(w.device,'capture'):
            try:
                image=w.device.capture();stamp=w.device.last_capture_at;w.last_image=image;recaptured=True
            except Exception as exc:
                LOG.info('%s world_arena fresh recapture skipped (%s)',w.id,type(exc).__name__)
        ft=self.__dict__.setdefault('frame_timing',{'age':[],'recaptured':0})
        if age is not None:ft['age'].append(age*1000)
        ft['recaptured']+=recaptured
        if len(ft['age'])>=150:
            v=sorted(ft['age']);ema=(getattr(w.device,'metrics',{}) or {}).get('read_ema_ms')
            LOG.info('%s world_arena frame age at tick ms p50/p90=%d/%d recaptured=%d/%d read_ema_ms=%s dropped_prefetch=%s',
                     w.id,v[len(v)//2],v[int(len(v)*.9)],ft['recaptured'],len(v),ema,
                     (getattr(w.device,'metrics',{}) or {}).get('stale_prefetch_dropped'))
            self.frame_timing={'age':[],'recaptured':0}
        _t_describe=time.monotonic()
        f=self.facts(image,now if stamp is None else stamp);self.last_facts=f
        self.note_turn_latency(f,None,time.monotonic()-_t_describe,stamp)
        if f.get('stage') in ('animation','opponent_turn','turn_pending') and f.get('match_id'):
            try:self.adapter.publish_draft_preview(f['match_id'])
            except Exception:LOG.exception('%s draft threat preview failed',self.w.id)
        if self.close_stray_screen(image,f,now):return True
        self.record_wings(f)
        if self.rearm_entry_when_outside(image,f):return True
        w.state='world_arena_'+str(f.get('stage','unknown'));w.expected=None
        w.observed_activity={'state':w.state,'facts':f,'updated':time.time()}
        w.frame={'state':w.state,'facts':f,'evidence':{'world_arena':True}}
        if self.task.get('no_more_matches'):self.runtime.queue_blocked=True
        deferred=self.runtime.controller.data.get('deferred_result')
        pending=self.runtime.controller.budget.data.get('pending')
        if self.reconcile_idle_result(f):return True
        if self.retire_unread_result(f):return True
        self.release_stall_block(f)
        if f.get('stage')=='result' and f.get('verified') is True:
            pending=self.runtime.controller.budget.data['pending']
            if (pending and f.get('match_id')==pending['id'] and f.get('wings')==pending['before']-1
                    and not self.runtime.controller.budget.practice()):
                if f.get('result') in ('victory','defeat','draw'):
                    self.journal.record(pending['id'],w.id,day(),f['result'],pending['before'],f['wings'])
                    self.task['summary']=self.journal.summary(day(),self.w.id)
                    self.task['remaining']=f['wings'];self.save()
        if self.hold_stopped_queue(f,now):return True
        if self.open_lobby_dungeon(image, f):return True
        if self.check_points_target(image, f):return True
        # The result ACK can otherwise plan a new queue in this same step.
        # 2026-11-08: account2 re-queued past a visible badge every time, since
        # settlement of the just-finished match always overlapped this check.
        hold_for_dungeon = (f.get('verified') is True and f.get('stage')=='lobby' and f.get('wings')
                           and self.can_service_dungeon(allow_result_ack=True)
                           and self.dungeon_complete_badge(image))
        was_blocked = self.runtime.queue_blocked
        if hold_for_dungeon:
            self.runtime.queue_blocked = True
        else:
            try:self.log_blocked_badge(image, f)
            except Exception:LOG.exception('%s dungeon badge diagnostics failed', w.id)
        try:
            action=self.runtime.step(f,time.monotonic())
        except Exception:
            # Preserve the latest guarded attempt before existing outer error
            # handling stops an uncertain input. Never treat it as a retryable
            # rejection, and never hide the original exception.
            try:self.record_frame_evidence(image,f,None)
            except Exception:LOG.exception('%s RTA exception evidence could not be queued',w.id)
            raise
        if hold_for_dungeon:
            self.runtime.queue_blocked = was_blocked or bool(self.task.get('no_more_matches'))
        if action is not None:
            w.last_action='world_arena_'+action.kind;w.history.append((time.time(),w.last_action))
            self.task['phase']=f.get('stage')
            LOG.info('%s world_arena action=%s value=%s stage=%s',w.id,action.kind,action.value,f.get('stage'))
            if action.kind=='queue':
                self.evidence_number=0
                if self.runtime.controller.budget.practice():self.note_practice(action.token.split(':')[0],None)
            self.note_turn_latency(f,action,0.0,stamp)
        self.record_frame_evidence(image,f,action)
        if (deferred!=self.runtime.controller.data.get('deferred_result')
                or pending!=self.runtime.controller.budget.data.get('pending')):
            self.task['controller']=self.runtime.controller.data;self.save()
        c=self.runtime.controller
        interrupted=c.budget.data.get('pending')
        if (self.task.get('no_more_matches') and f.get('stage')=='lobby' and f.get('verified') is True
                and interrupted and c.data.get('spectator_interrupted_queue')==interrupted['id']
                and f.get('wings')==interrupted['before'] and not c.data.get('pending_action')):
            # No dismissed this exact pre-queue notice and the unchanged idle
            # lobby proves no match started. A normal-activity request can leave.
            c.budget.data['pending']=None;c.data['spectator_interrupted_queue']=None
            self.task['controller']=c.data;self.save()
        if (self.task.get('no_more_matches') and f.get('stage')=='lobby'
                and not c.budget.data.get('pending') and not c.data.get('pending_action') and not c.data.get('deferred_result')):
            self.task.update(enabled=False,phase='stopped');self.save()
        if (f.get('stage')=='lobby' and not c.budget.data.get('until_empty')
                and self.runtime.controller.budget.data['completed']>=self.runtime.controller.budget.data['limit']):
            self.task.update(enabled=False,validation_probe=False,phase=('request_complete' if self.task.get('batch_request') else
                             'daily_complete' if self.task.get('run_daily') else 'validation_complete'),
                             metrics=dict(self.runtime.metrics),adapter_metrics=dict(self.adapter.metrics))
            self.save()
        if self.task.get('batch_request'):
            progress=self.budget_summary()
            if self.task.get('request_progress')!=progress:
                self.task['request_progress']=progress;self.save()
            if (f.get('verified') is True and f.get('stage')=='lobby' and f.get('wings')==0 and self.task.get('enabled')
                    and not c.budget.practice()):
                if c.budget.data.get('until_empty') and not c.budget.data.get('pending'):
                    self.task.update(enabled=False,no_more_matches=True,phase='request_complete',wing_drain_complete=True)
                elif not c.budget.data.get('until_empty'):
                    self.task.update(enabled=False,no_more_matches=True,phase='request_waiting_wings',waiting_wings_day=day())
                else:return True
                self.runtime.queue_blocked=True;self.save()
        # Capture/image encoding, slow OCR, network and per-tick DB writes do
        # not belong to the input decision path. Only queue/result/fault persist.
        return True
