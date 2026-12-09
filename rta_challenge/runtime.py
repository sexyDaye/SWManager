"""Challenge pilot: its own ownership, session, actions and result evidence.

Pixel/skill readers are read-only shared primitives instantiated separately.
No WorldCycle/Controller, normal WingBudget or ranked MatchJournal is created.
"""
import ctypes, hashlib, json, logging, sqlite3, threading, time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import cv2
import numpy as np
from PIL import Image
from rta_local.device import DeviceError,MuMuDevice,expired_before_send
from rta_local.runner import PolicyAdapter
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena import catalog_decision
from swmanager.world_arena_live import WorldVision
from .session import Session
from .notices import NoticeReader
from .session import day

ENTRY_TRANSITION_SECONDS=30
# 2026-11-18 23h (all accounts): an upper skill whose selection is not seen on
# screen, or that has no decidable target, used to wait out the whole turn
# timer (7 turns today, Chandra x4). Same rule as the ranked runtime
# (SKILL_SELECTION_GRACE_SECONDS=1.2): after the grace, select the verified
# basic attack instead. A skill selection is not an attack, so this never
# repeats an uncertain attack/target input.
SKILL_SELECTION_GRACE_SECONDS=1.5
# The buttonless run-end overlay ignores touches while it animates in. A tap
# 0.3 s after it appeared was dropped and the unacknowledged guard stopped
# account1/account3 (22:23, 22:28). Wait for it to settle, then re-tap the
# same background point only while the verified overlay is still showing.
RUN_END_SETTLE_SECONDS=1.5
RUN_END_RETAP_SECONDS=3.0
RUN_END_MAX_TAPS=5
# Grade-independent run-end crest anchor (statue inside the crest, 1000x562).
STATUE_BOX=(445,185,555,262)
STATUE_LIMIT=.85

class RendererDevice(MuMuDevice):
    """2026-11-20 14:25-14:50: with the PC at 100 % CPU every challenge frame was
    an in-emulator ADB screencap (1920x1080 RGBA); capture plus reading passed
    the 1 s input limit and skill/target taps were dropped ('Device frame
    expired'), turns timed out and account2 was retired. Read the same VM's
    native MuMu renderer that the manager device already owns and verifies
    against ADB; it falls back to ADB when the renderer is busy or unavailable."""
    renderer=None
    def _read_frame(self):
        renderer=self.renderer
        if renderer is not None:
            if self.stop.is_set():raise DeviceError('Stopped')
            self.check_binding()
            frame=renderer.read(super()._read_frame)
            if frame is not None:return frame
        return super()._read_frame()
    def swipe(self,start,end,duration_ms=700):
        """2026-11-20 SWC pool scan: a slow drag moves the pool exactly the drag
        distance (a fast one flings past pages). Same freshness gate as tap."""
        import subprocess
        from rta_local.device import InputUncertain
        if self.stop.is_set():raise DeviceError('Stopped')
        self.check_binding()
        if self.last_capture_at is None or not 0<=time.monotonic()-self.last_capture_at<=self.max_frame_age:
            raise DeviceError('Device frame expired; no input sent')
        (x,y),(x2,y2)=map(lambda q:tuple(map(round,q)),(start,end))
        with self.lock:
            try:self.command(['shell','input','touchscreen','swipe',str(x),str(y),str(x2),str(y2),str(int(duration_ms))],timeout=self.timeout+duration_ms/1000)
            except (subprocess.TimeoutExpired,DeviceError,OSError) as exc:
                raise InputUncertain('MuMu swipe outcome uncertain; wait for explicit reconciliation') from exc
            finally:self.invalidate_prefetch()
        return True

class Ownership:
    def __init__(self,root,account,permit):
        self.root=Path(root);self.account=account
        self.permit=json.loads(Path(permit).read_text(encoding='utf8'))
        if self.permit.get('account')!=account:raise ValueError('challenge_not_authorized')
        self.check()
    def check(self):
        stop=self.root/'data-runtime/STOP'
        signature=[stop.stat().st_mtime_ns,hashlib.sha256(stop.read_bytes()).hexdigest()] if stop.exists() else None
        if signature!=self.permit['stop']:raise RuntimeError('새 긴급정지: 챌린지 입력 중단')
        if ctypes.windll.user32.GetAsyncKeyState(0x77)&0x8000:raise RuntimeError('F8 긴급정지')
        if (self.root/'data-runtime/RESTART_HOLD').exists():raise RuntimeError('관리자 재시작 대기')
        with sqlite3.connect((self.root/'data-runtime/ledger.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
            pauses={a:json.loads(v) for a,v in db.execute("select account,value from account_flags where name='manual_pause'")}
            if pauses.get(self.account)!=self.permit['pauses'][self.account] or not pauses.get(self.account):raise RuntimeError('관리자 입력 소유권 변경')
            if db.execute("select id from operations where account=? and status in ('pending','uncertain')",(self.account,)).fetchone():
                raise RuntimeError('미정산 거래 확인 필요')
        # Certify the no-change boundary again before every actual input.
        for name,digest in self.permit['normal_hashes'].items():
            if hashlib.sha256((self.root/name).read_bytes()).hexdigest()!=digest:
                raise RuntimeError('기존 월드아레나 파일 변경: 챌린지 중단')

class ChallengeVision:
    """Only calibrated challenge-specific controls can queue another match."""
    def __init__(self,root):
        self.root=Path(root)
        self.ref=Image.open(self.root/'profiles/templates/challenge/lobby-reference.png').convert('RGB').resize((1000,562))
        self.result_ref=np.asarray(Image.open(self.root/'profiles/templates/challenge/result-defeat-reference.png').convert('RGB').resize((1000,562)),np.float32)
        self.end_ref=np.asarray(Image.open(self.root/'profiles/templates/challenge/run-end-reference.png').convert('RGB').resize((1000,562)),np.float32)
    _small=None
    def small(self,image):
        """2026-11-20 speed: run_end/result/lobby each shrank the same frame
        (~20 ms each). One read-only 1000x562 float array per frame object."""
        cached=self._small
        if cached is not None and cached[0] is image:return cached[1]
        a=np.asarray(image.convert('RGB').resize((1000,562)),np.float32);a.flags.writeable=False
        self._small=(image,a);return a
    def run_end(self,image):
        a=self.small(image);r=self.end_ref
        def score(box,mask):
            x,y,x2,y2=box;p=mask(a[y:y2,x:x2]);t=mask(r[y:y2,x:x2])
            return cv2.minMaxLoc(cv2.matchTemplate(p,t,cv2.TM_CCOEFF_NORMED))[1] if t.std()>.01 else 0
        white=lambda p:((p.min(2)>150)&(p.max(2)-p.min(2)<95)).astype(np.float32)
        # Win count and award grade may change. Neither is an anchor. This is
        # the actual tap-to-dismiss award overlay, with no confirm button.
        actual=self.gold(a[355:389,418:586]);reference=self.gold(r[355:389,418:586]);kernel=np.ones((3,3),np.uint8)
        # Windows-rendered attachment and direct MuMu frames have different
        # one-pixel antialiasing. Require both text shapes to cover each other,
        # plus the independent crest; do not lower the generic icon thresholds.
        text_match=(reference.sum()>500 and .75<actual.sum()/reference.sum()<1.3
                    and min((actual*cv2.dilate(reference,kernel)).sum()/max(1,actual.sum()),
                            (reference*cv2.dilate(actual,kernel)).sum()/reference.sum())>.94)
        if text_match and (score((420,150,580,192),white)>.86 or self.statue_score(a)>=STATUE_LIMIT):
            return {'stage':'challenge_run_end','stage_id':'challenge_run_end','verified':True,
                    'result':'defeat','result_source':'verified_run_end_overlay',
                    'controls':{'close_run_end':[round(image.width*.677),round(image.height*156/562)]}}
        return None
    def entry_button(self,pil,world_vision):
        """World Arena lobby button that opens this mode (1000x562 point)."""
        if all(world_vision.hit(pil,n) for n in ('lobby_title','ranking','challenge')):return (861,413)
        return None
    def statue_score(self,a):
        """2026-11-20 12:59 account3: a 6-win run end shows a GOLD crest; the
        white-mask crest anchor (silver 1-win reference) scored 0.40 and the
        overlay stalled for 180 s. The hooded statue inside the crest is the
        same grey figure at every grade: 6-win 0.96, saved run ends 0.99,
        other challenge frames at most 0.31."""
        x,y,x2,y2=STATUE_BOX;gray=lambda p:cv2.cvtColor(p,cv2.COLOR_RGB2GRAY)
        template=gray(self.end_ref[y:y2,x:x2]);patch=gray(a[y-6:y2+6,x-6:x2+6])
        return cv2.minMaxLoc(cv2.matchTemplate(patch,template,cv2.TM_CCOEFF_NORMED))[1]
    @staticmethod
    def caption_match(actual,reference):
        """'챌린지 배틀' caption above the result panels.

        2026-11-18 22:29 account2: an opponent monster standing behind the
        caption raised the whole-patch mean difference to 13.5 (limit 10) and
        the final defeat was never settled (stalled 180 s). The caption text
        itself was identical (masked diff 3.1). Accept the old whole-patch
        match, or the white caption glyphs matching each other both ways."""
        if float(np.abs(actual-reference).mean())<=10:return True
        white=lambda p:((p.min(2)>170)&(p.max(2)-p.min(2)<70)).astype(np.float32)
        rt=white(reference);at=white(actual)
        if rt.sum()<300:return False
        mask=rt>0;kernel=np.ones((3,3),np.uint8)
        masked=float(np.abs(actual[mask]-reference[mask]).mean())
        ref_in_actual=float((rt*cv2.dilate(at,kernel)).sum()/rt.sum())
        actual_in_ref=float((at*cv2.dilate(rt,kernel)).sum()/max(1.0,at.sum()))
        # 2026-11-19 13:26 account3: a white-haired monster behind the caption put
        # extra white pixels around identical glyphs (0.855). The glyphs must be
        # fully present; surplus background white is allowed down to 0.75.
        return masked<=10 and ref_in_actual>=.97 and actual_in_ref>=.75
    @staticmethod
    def gold(p):
        return ((p[...,0]>150)&(p[...,1]>90)&(p[...,2]<170)&(p[...,0]>p[...,2]*1.25)).astype(np.float32)
    def result(self,image):
        a=self.small(image);r=self.result_ref
        # The Challenge Battle caption, plus OUR result word. Never classify
        # the opponent's WIN as ours; no ranked result can pass the caption.
        if not self.caption_match(a[124:151,438:564],r[124:151,438:564]):return None
        scene=self.gold(a[398:438,140:217]);labels={
            'defeat':self.gold(r[403:429,144:203]),
            'victory':self.gold(r[403:429,587:642])}
        scores={k:cv2.minMaxLoc(cv2.matchTemplate(scene,v,cv2.TM_CCOEFF_NORMED))[1] for k,v in labels.items()}
        ranked=sorted(scores,key=scores.get,reverse=True)
        if scores[ranked[0]]<.90 or scores[ranked[0]]-scores[ranked[1]]<.10:return None
        return {'stage':'result','stage_id':'result','verified':True,'result':ranked[0],
                'controls':{'close_result':[round(image.width*.677),round(image.height*156/562)]},
                'result_source':'challenge_own_panel'}
    def lobby(self,image):
        actual=self.small(image)
        ref=np.asarray(self.ref,np.float32)
        def hit(box):
            x,y,x2,y2=box
            return float(np.abs(actual[y:y2,x:x2]-ref[y:y2,x:x2]).mean())<9
        if hit((224,42,779,82)) and hit((684,458,869,499)):
            hearts=[]
            for x in (755,794,833):
                p=actual[179:198,x-10:x+10];r,g,b=p[...,0],p[...,1],p[...,2]
                orange=((r>150)&(g<180)&(b<100)&(r>g*1.3)).mean()
                grey=((p.max(2)-p.min(2)<25)&(r>70)&(r<200)).mean()
                hearts.append(1 if orange>.6 else 0 if grey>.7 else None)
            lives=sum(hearts) if None not in hearts else None
            return {'stage':'challenge_lobby','verified':lives is not None,'lives':lives,
                    'zero_streak':hit((761,137,823,161)),
                    'close_point':([round(image.width*895/1000),round(image.height*31/562)] if hit((873,11,916,53)) else None),
                    'point':[round(image.width*775/1000),round(image.height*480/562)]}
        return None

class Planner:
    """Challenge selection uses the current random pool, never owned ranked decks."""
    SCAN_MOVES=4   # (kept for older saved state)
    NAV_MOVES=5    # swipes toward the chosen monster's page per pick decision
    def __init__(self,reader,session):self.reader=reader;self.session=session
    def pool_state(self,f):
        """Per-match SWC pool map: page index -> identities seen there, banned tiles."""
        st=self.session.data.get('swc_pool')
        if not st or st.get('match')!=f.get('match_id'):
            st=self.session.data['swc_pool']={'match':f.get('match_id'),'pages':{},'index':0,'edge':None,'missing':[],'nav':{}}
        return st
    SCAN_PAGES=3      # right swipes on our first pick turn of a match (page map)
    MAP_COMPLETE=40   # known monsters before the saved page map replaces the scan
    def page_map(self):
        cached=getattr(self,'_page_map',None)
        if cached is None:
            path=self.page_map_path()
            try:cached=json.loads(path.read_text(encoding='utf8')) if path and path.exists() else {}
            except (OSError,ValueError):cached={}
            self._page_map=cached
        return cached
    def page_map_path(self):
        root=getattr(self.session,'path',None)
        return Path(root).parent/'pool-pages.json' if root else None
    def save_page_map(self,known):
        path=self.page_map_path()
        if not path:return
        try:path.write_text(json.dumps(known,ensure_ascii=False,indent=1),encoding='utf8')
        except OSError:pass
    # 2026-11-20 21:30 user rule: read, decide and pick within 1 s of our turn. A pool
    # swipe costs 1.2-2.5 s (measured 3-8 s picks), so our turn never scrolls: the
    # best monster on the visible page goes in at once.
    MOVES_PER_TURN=0  # swipes toward a remembered page before taking the best visible
    def swc_pick(self,f,swc,available,team,tentative):
        """2026-11-20 user rule: decide the best monster for the opponent's picks
        from every usable monster and go to its position. 20:35 fix: deciding on
        never-seen monsters made turns scroll until the timer auto-picked; now one
        scan per match builds the page map, the choice is made among monsters
        actually seen (pre-bans and picks excluded), and a pick always goes in."""
        opponents=[str(v) for v in (f.get('monster_ids') or {}).values() if v]
        st=self.pool_state(f)
        page_ids=[m for m in (f.get('pool_page_ids') or []) if m]
        if page_ids and st['pages']:
            best=max(st['pages'],key=lambda i:len(set(st['pages'][i]['ids'])&set(page_ids)))
            if len(set(st['pages'][best]['ids'])&set(page_ids))>=max(3,len(page_ids)//2):st['index']=int(best)
        st['pages'][str(st['index'])]={'ids':page_ids,'available':list(available)}
        turn=st.setdefault('turns',{}).setdefault(str(f.get('stage_id')),{'moves':0})
        known=self.page_map()
        changed=False
        for m in page_ids:
            if known.get(m)!=st['index']:known[m]=st['index'];changed=True
        if changed:self.save_page_map(known)
        if not st.get('scanned') and len(known)>=self.MAP_COMPLETE:
            # 2026-11-20 21:00: the per-match scan made the first pick land with
            # 2-3 s left. The page map from earlier matches is reused instead.
            st['scanned']=True;st.setdefault('pages',{})
            for m,i in known.items():
                page=st['pages'].setdefault(str(i),{'ids':[],'available':[]})
                if m not in page['ids']:page['ids'].append(m)
                if str(i)!=str(st['index']) and m not in page['available']:page['available'].append(m)
        if not st.get('scanned'):
            if st.get('scan_moves',0)<self.SCAN_PAGES and st['edge'] is None:
                st['scan_moves']=st.get('scan_moves',0)+1;self.session.save()
                return ('scroll_pool','right')
            st['scanned']=True
        banned=set(getattr(self.reader,'swc_banned',()) or ())
        taken=set(tentative)|set(f.get('own',[]))|set(opponents)|banned
        seen=list(dict.fromkeys(m for i in sorted(st['pages'],key=int) for m in st['pages'][i]['available'] if m not in taken))
        picks_left=f.get('pick_count',1)-len(tentative)
        choice,top=swc.pick(seen or available,team,opponents,picks_left)
        if choice not in available:
            # 2026-11-20 user rule: act within 1 s of our pick turn. A page move costs
            # 2-3 s; when one of the overall top 3 is on this page, take it now.
            near=next((m for m in top if m in available),None)
            if near:choice=near
        if choice in available:
            self.session.data.setdefault('swc_pick_reasons',[]).append({**swc.last,'pages':len(st['pages']),'picked':choice})
            return ('pick',choice)
        where=[int(i) for i,p in st['pages'].items() if choice in p['available']]
        if where and turn['moves']<self.MOVES_PER_TURN:
            turn['moves']+=1;self.session.save()
            return ('scroll_pool','left' if where[0]<st['index'] else 'right')
        if available:
            choice,_=swc.pick(available,team,opponents,picks_left)
            if choice:
                self.session.data.setdefault('swc_pick_reasons',[]).append({**swc.last,'pages':len(st['pages']),'fallback':'visible_page'})
                return ('pick',choice)
        return None
    def scan_state(self,f):
        scans=self.session.data.setdefault('swc_scan',{})
        key=f"{f.get('match_id')}:{f.get('stage_id')}"
        if key not in scans:
            scans.clear()   # only the current pick turn is kept
            scans[key]={'pages':{},'index':0,'done':False,'moves':0,'nav':0}
        return scans[key]
    def scrolled(self,f,pending,moved):
        st=self.pool_state(f);direction=pending['action'][1]
        if moved:st['index']+=1 if direction=='right' else -1
        elif direction=='right':st['edge']=st['index']   # unchanged page: right edge reached
        self.reader._swc_realign=True    # the next pool read checks the column phase once
        self.session.save()
    def choose(self,f):
        if not f.get('verified'):return None
        s=f['stage'];c=f.get('controls',{});data=self.reader.controller.data
        if s=='challenge_end_notice':return ('confirm_end_notice',None)
        if s=='challenge_run_end':return ('close_run_end',None)
        if s=='result':return ('close_result',None) if f.get('result') in ('victory','defeat','draw') else None
        if s=='swc_preban':
            key=(self.session.data.get('current') or {}).get('id')
            state=self.session.data.setdefault('swc_preban',{})
            if state.get('match')!=key:state.clear();state['match']=key
            now=time.time()
            if state.get('confirmed'):
                if now-state.get('confirmed_at',now)<3:return None
                # Still on PRE-BAN 3 s after confirming: the game answered '밴 몬스터가
                # 선택되지 않았습니다' (20:58 account3). Close it and select again.
                state.pop('confirmed',None);state.pop('selected',None);state['popups']=state.get('popups',0)+1
                self.session.save()
                return ('preban_popup_ok',None) if state['popups']<=3 else None
            options=(f.get('controls') or {}).get('preban') or {}
            choice=next((m for m in SWC_BAN_ORDER if m in options),None)
            if state.get('selected') and state['selected'] in options:
                if now-state.get('selected_at',now)<1.5:return None   # let the selection register
                state.update(confirmed=True,confirmed_at=now);self.session.save();return ('confirm_preban',None)
            if choice:
                state.update(selected=choice,selected_at=now);self.session.save();return ('preban',choice)
            if not state.get('tab'):
                state['tab']=True;self.session.save();return ('preban_tab',None)
            # Neither available (both taken): the game's own timer picks; do not guess.
            return None
        if not f.get('own_turn'):return None
        if s=='pick':
            tentative=f.get('tentative',[])
            if len(tentative)==f.get('pick_count') and f.get('confirm_enabled'):return ('confirm_pick',None)
            available=[m for m in f.get('available',[]) if m not in tentative+f.get('own',[])+f.get('opponent',[])]
            if not available:return None
            catalog=self.reader.controller.planner.catalog
            def roles(mid):
                monster=catalog['monsters'][mid]
                return {r for sid in monster['skill_ids'] for r in catalog['skills'][str(sid)]['roles']}
            team=f.get('own',[])+tentative
            swc=getattr(self,'swc',None)
            if swc is not None:
                action=self.swc_pick(f,swc,available,team,tentative)
                if action:return action
            draft=getattr(self,'draft',None)
            if swc is None and draft is not None:
                # 2026-11-21 user rule: challenge picks use the shared draft engine with
                # the challenge's own results (2026-11-18~20: 268 matches; e.g. Ramael
                # & Judiah fielded 87x at 15% vs 30% average was picked by role alone).
                try:
                    opponents=[str(v) for v in (f.get('monster_ids') or {}).values() if v]
                    choice,top=draft.pick(available,team,opponents,f.get('pick_count',1)-len(tentative))
                    if choice in available:
                        self.session.data.setdefault('swc_pick_reasons',[]).append({**draft.last,'picked':choice})
                        return ('pick',choice)
                except Exception:
                    logging.getLogger('swmanager').exception('challenge draft pick failed; role priority used')
            teamroles=set().union(*(roles(mid) for mid in team)) if team else set()
            def priority(mid):
                r=roles(mid)
                return (int('heal' in r and 'heal' not in teamroles)*4+
                        int('strip' in r and 'strip' not in teamroles)*3+
                        int('immunity' in r and 'immunity' not in teamroles)*2+
                        int('control' in r and 'control' not in teamroles),-available.index(mid))
            return ('pick',max(available,key=priority))
        if s=='ban':
            opponents=f.get('opponent',[])
            if not opponents:return None
            state=self.session.data
            if state.get('ban_confirm_sent')==f['match_id']:return None
            intent=state.get('ban_intent') or {}
            if intent.get('match')==f['match_id'] and intent.get('target') in opponents:
                choice=intent['target']
            else:
                leaders=self.reader.controller.planner.leader_candidates(opponents,f.get('monster_ids'))
                choice=f.get('selected_ban') or next((m for m in opponents if m in leaders),opponents[0])
                swc=getattr(self,'swc',None)
                if swc is not None and not f.get('selected_ban'):
                    # 2026-11-20 user rule: always ban. Fire Art Master first, then
                    # fire Harg, then the threat evaluation; unknown ids -> first slot.
                    ids={slot:str(mid) for slot,mid in (f.get('monster_ids') or {}).items() if slot in opponents}
                    fixed=next((slot for want in SWC_BAN_ORDER for slot,mid in ids.items() if mid==want),None)
                    if fixed:choice=fixed
                    elif f.get('roster_identity_verified'):choice=swc.ban(opponents,f.get('monster_ids'),f.get('own',[])) or choice
                state['ban_intent']={'match':f['match_id'],'target':choice,'reason':'fixed_until_confirm'}
            if f.get('selected_ban')==choice:
                return ('confirm_ban',None) if f.get('confirm_enabled') else None
            return ('ban',choice)
        if s=='leader':
            remaining=f.get('remaining',[])
            eligible=f.get('leader_eligible',[])
            from swmanager.skill_catalog import best_leader
            draft=getattr(getattr(self,'swc',None),'policy',None)
            capped=bool(draft and any('speed_cap' in draft.own[m].answers for m in remaining if m in draft.own))
            leader=(best_leader(self.reader.controller.planner.catalog['monsters'],remaining,speed_capped=capped)
                    or next((m for m in remaining if m in eligible),next(iter(f.get('leader_selectable',[])),None)))
            if leader:return ('confirm_leader',None) if f.get('selected_leader')==leader else ('leader',leader)
        if s=='turn':
            token=f['match_id']+':'+f['stage_id']
            selection=data.get('selection')
            if not selection or selection['token']!=token:
                decision=catalog_decision(self.reader.controller.planner,f)
                if not decision:return self.undecided_turn(f,token,c)
                if decision:
                    data['selection']={'token':token,'slot':decision.slot,'skill_id':decision.skill_id,'reason':decision.reason,'at':time.time()}
                    if f.get('selected_skill')==decision.slot and decision.target_id is not None:
                        # 2026-11-20 21:40 user rule (act within 1 s): 27 of 60 skill taps
                        # re-selected the skill the game already had highlighted (skill 1
                        # at turn start), then waited ~0.75 s for the highlight. Aim now.
                        return ('target',decision.target_id)
                    return ('skill',decision.slot)
                return None
            if f.get('selected_skill')!=selection['slot']:return self.basic_fallback(f,token,selection)
            decision=catalog_decision(self.reader.controller.planner,f,selection['skill_id'])
            if decision and decision.target_id is not None:return ('target',decision.target_id)
            skill=self.reader.controller.planner.skills[str(selection['skill_id'])]
            masks=f.get('valid_skill_targets')
            # None = no target masks at all (2026-11-21 Karuel); [] = masks say nothing is aimable.
            allowed=None if masks is None else (masks.get(selection['skill_id'],masks.get(str(selection['skill_id']),[])) or [])
            if skill['target'] in ('self','ally','allies'):
                # 'ally' (single ally: Chandra Defend, Twin Angels Horn) was
                # missing here, so a confirmed ally skill could never be aimed.
                # 2026-11-20: tap only an ally with a real green arrow when one is
                # visible; bar-derived guesses (yellow) made self skills (Elder Horn,
                # Karuel) and team heals (Woosa 3) tap a non-target and the turn timed out.
                target=green_ally(f,allowed,c.get('target',{}),skill['target'])
                if target:return ('target',target)
            elif skill['target']=='enemy' and selection.get('slot')!=1:
                # 23:33 account1 Shi Hou: skill 2 shown as selected, legal enemy
                # arrows visible, but no catalog target -> the turn fell back to
                # basic. Use the confirmed skill on the lowest-HP legal enemy.
                hp={u.get('id'):u.get('hp') for u in f.get('enemies') or []}
                legal=[m for m in (allowed or []) if m in c.get('target',{}) and str(m).startswith('enemy')]
                if legal:
                    return ('target',min(legal,key=lambda m:(hp.get(m) if isinstance(hp.get(m),(int,float)) else 1,str(m))))
            return self.basic_fallback(f,token,selection)
        return None
    def undecided_turn(self,f,token,controls):
        """2026-11-21 11:17 account3: an own turn with no parsed allies/enemies (green arrows
        over all four allies, Karuel skill 1) produced no decision for 9.5 s and timed out.
        After the grace, aim the highlighted skill at a target the screen offers."""
        data=self.reader.controller.data
        seen=data.get('undecided')
        if not seen or seen.get('token')!=token:
            data['undecided']={'token':token,'at':time.time()};return None
        if seen.get('sent') or time.time()-seen['at']<UNDECIDED_GRACE_SECONDS:return None
        targets=controls.get('target',{})
        enemy=[m for m in targets if str(m).startswith('enemy')]
        hp={u.get('id'):u.get('hp') for u in f.get('enemies') or []}
        target=(min(enemy,key=lambda m:(hp.get(m) if isinstance(hp.get(m),(int,float)) else 1,str(m))) if enemy
                else green_ally(f,None,targets,'ally'))
        if not target:return None
        seen['sent']=True
        logging.getLogger('swmanager').info('challenge turn %s undecided for %.1fs -> skill %s on %s',
                                            token,UNDECIDED_GRACE_SECONDS,f.get('selected_skill'),target)
        return ('target',target)

    def basic_fallback(self,f,token,selection):
        """Upper skill not confirmed / not aimable within the grace: verified basic attack."""
        if selection.get('fallback') or selection.get('slot')==1:return None
        if not selection.get('at'):
            # A selection restored from before this change starts its grace now.
            selection['at']=time.time();return None
        if time.time()-float(selection['at'])<SKILL_SELECTION_GRACE_SECONDS:return None
        if f.get('selected_skill')!=selection.get('slot') and not selection.get('retapped'):
            # 23:36 account1 Anavel: the skill-3 tap at turn start was dropped
            # by the game (skill 1 still highlighted). Selecting a skill is not
            # an attack, so tap the same upper skill once more first.
            selection.update(retapped=True,at=time.time())
            return ('skill',selection['slot'])
        planner=self.reader.controller.planner
        decision=catalog_decision(planner,{**f,'force_basic_attack':True,'valid_skill_targets':None},record=False)
        if not decision or decision.slot!=1:return None
        self.reader.controller.data['selection']={'token':token,'slot':1,'skill_id':decision.skill_id,
            'reason':'선택 스킬 미확인 · 평타 전환 (%s번 스킬)'%selection.get('slot'),'fallback':True,
            'from_slot':selection.get('slot'),'at':time.time()}
        logging.getLogger('swmanager').info('challenge skill %s unconfirmed on %s -> basic attack',selection.get('slot'),token)
        if f.get('selected_skill')!=1:return ('skill',1)
        basic=catalog_decision(planner,f,decision.skill_id)
        if basic and basic.target_id is not None:return ('target',basic.target_id)
        return None

UNDECIDED_GRACE_SECONDS=1.5   # own turn without any decision (no parsed units)
SIGN_LOOKALIKES=str.maketrans({'十':'+','＋':'+','一':'-','—':'-','–':'-','－':'-','ー':'-'})
MINUS_LIKE=frozenset('-_~=ㅡ')   # 2026-11-24: OCR forms of the minus sign
SWC_BAN_ORDER=('23712','21012')   # fire Art Master (Jeogun), fire Harg (Racuni)
SWC_SCROLL=(850,262,430)   # 1000x562: 588 = 7 tiles of 84, row 430 inside the pool
def green_ally(f,allowed,controls,kind):
    """Shared ally aim (challenge/SWC; ranked uses the same rule)."""
    allies={u.get('id'):u for u in f.get('allies') or []}
    legal=[m for m in (allowed or []) if m in controls]
    if allowed is None:
        # 2026-11-21 11:17 account3 Karuel and Lanoah skill 1 ('ally target's Attack Bar',
        # catalog target 'self'): no target masks, green arrows over all four allies ->
        # nothing was aimed and the turn timed out (skill 1 has no basic fallback).
        legal=[m for m in controls if str(m).startswith('ally')]
    green=[m for m in legal if (allies.get(m) or {}).get('affinity')=='green']
    if kind=='self':
        if len(green)==1:return green[0]
        if len(legal)==1:return legal[0]
        if allowed is not None or len(legal)<2:return None   # masked yellow guesses: never tap
        kind='ally'   # no masks, several arrowed allies: a single-ally skill tagged 'self' 
    pool=green or legal
    if not pool:return None
    if kind=='ally':   # single-ally support: the most hurt real recipient
        return min(pool,key=lambda m:((allies.get(m) or {}).get('hp',1),str(m)))
    return pool[0]

def point(f,action):
    kind,value=action
    if kind=='scroll_pool':
        size=f.get('size') or (1920,1080)
        if value not in ('left','right') or f.get('stage')!='pick':return None
        a,b,y=SWC_SCROLL;a,b=(a,b) if value=='right' else (b,a)
        return [[round(a*size[0]/1000),round(y*size[1]/562)],[round(b*size[0]/1000),round(y*size[1]/562)]]
    p=f.get('controls',{}).get(kind)
    return p.get(str(value),p.get(value)) if isinstance(p,dict) else p

def acknowledged(p,f):
    if f.get('verified') is not True:return False
    kind,value=p['action'];changed=f.get('stage_id')!=p['stage_id'] or f.get('match_id')!=p['match_id']
    if kind=='pick':return value in f.get('tentative',[])+f.get('own',[])
    if kind=='ban':return f.get('selected_ban')==value or changed
    if kind=='leader':return f.get('selected_leader')==value or changed
    if kind=='skill':return f.get('selected_skill')==value or changed
    if kind=='target':return changed or f.get('stage') in ('animation','result','opponent_turn')
    if kind in ('confirm_ban','confirm_leader'):
        marker='selected_ban' if kind=='confirm_ban' else 'selected_leader'
        return changed or bool(f.get(marker) and f.get('confirm_enabled') is False and f.get('own_turn') is False)
    return changed

class Runner:
    def __init__(self,root,account,permit,state,limit=30,adopt=False,*,owner=None,on_frame=None,entry=None,renderer=None,mode='challenge'):
        self.root=Path(root);self.owner=owner or Ownership(root,account,permit)
        self.on_frame=on_frame;self.entry=entry
        self.mode=mode;self.mode_spec=MODES[mode]
        self.session=Session(state,account,limit,mode=mode);self.out=Path(state).parent/'evidence';self.out.mkdir(parents=True,exist_ok=True)
        self.lock_path=Path(state).parent/(account+'.lock')
        # A second process must never own the same challenge/device concurrently.
        import os,msvcrt
        self.lock_path.parent.mkdir(parents=True,exist_ok=True)
        self.lock_file=self.lock_path.open('a+b');self.lock_file.write(b'0');self.lock_file.flush();self.lock_file.seek(0)
        try:msvcrt.locking(self.lock_file.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise RuntimeError('챌린지가 이미 실행 중입니다.')
        cfg=json.loads((self.root/'manager-config.json').read_text(encoding='utf8'));a=next(a for a in cfg['accounts'] if a['id']==account)
        try:
            self.device=RendererDevice(cfg['adb_executable'],a['vm_config'],a['serial'],threading.Event(),timeout=5,fast_capture=True)
            self.device.renderer=renderer;self.device.connect()
        except Exception:
            # 2026-11-19: release the account lock at once so a device-wait retry
            # (MuMu still booting) is not refused as a second runner.
            try:self.lock_file.close()
            except OSError:pass
            raise
        self.device.max_frame_age=1.0  # Same bounded live-input age as the ranked local engine.
        self.profile=json.loads((self.root/self.mode_spec['profile']).read_text(encoding='utf8'))
        planner=SkillPlanner.load(self.root/self.profile['catalog'])
        self.context=SimpleNamespace(favorites=self.profile['favorites'],planner=planner,data={'selection':None,'pending_action':None},budget=SimpleNamespace(data={'pending':None,'results':[]}))
        self.reader=PolicyAdapter(account,self.context,WorldVision(self.root/'profiles',{}),self.profile,self.root)
        self.retire_old_saved_match()
        if self.session.data['current'] and self.session.data['phase']=='in_match':
            # A durable challenge reservation proves origin across a worker
            # restart; live timer + two icons still prove the actual actor.
            self.reader.combat=True;self.reader.last_stage='animation'
        for key,value in self.session.data.get('reader_state',{}).items():
            if value is not None and key in {'turn_number','turn_actor','own_turn','turn_form','last_turn_timer','last_stage','committed','final_roster'}:
                setattr(self.reader,key,value)
        current=self.session.data.get('current') or {}
        fielded=(current.get('draft') or {}).get('remaining')
        if current.get('id') and fielded:
            # 2026-11-20 20:57 account1: a restart mid-battle reset the fielded list to
            # the whole pool; single-icon actor reading and the fast icon scope were
            # off and the turn idled ('actor_icons_unverified'). Restore it.
            self.reader.roster_match=current['id']
            self.reader.panel.monster_ids=list(fielded)
        self.vision=self.mode_spec['vision'](root);self.notices=NoticeReader();self.planner=Planner(self.reader,self.session)
        if mode=='swc':
            from .swc_draft import SwcDraft,PoolLearner
            self.planner.swc=SwcDraft(planner)
            PoolLearner(self.reader,self.root/'profiles/templates/swc/draft').install()
            settle=self.session.settle
            def settle_and_log(result,source='verified_result'):
                done=settle(result,source)
                if done:self.after_swc_match()
                return done
            self.session.settle=settle_and_log
        elif mode=='challenge':
            # 2026-11-21: same draft engine as SWC, challenge data only.
            from .swc_draft import SwcDraft
            self.planner.draft=SwcDraft(planner,mode='challenge')
            settle=self.session.settle
            def settle_and_learn(result,source='verified_result'):
                done=settle(result,source)
                if done:
                    try:
                        match=self.session.data['matches'][-1]
                        reasons=self.session.data.pop('swc_pick_reasons',None)
                        if reasons:match.setdefault('draft',{})['pick_reasons']=reasons;self.session.save()
                        self.planner.draft.refresh()
                    except Exception:
                        logging.getLogger('swmanager').exception('%s challenge draft refresh failed',account)
                return done
            self.session.settle=settle_and_learn
        self.started=time.monotonic();self.last_progress=self.started;self.last_stage=None;self.seq=0
        self.entry_gate=None;self.navigate_since=None
        if adopt and not self.session.data['current']:
            # Adoption is calibration-only, requiring the saved challenge queue proof.
            proof=Path(permit).parent/'start.png'
            if account!='account2' or not proof.exists():raise ValueError('challenge_adoption_not_proven')
            self.session.reserve(adopt=True)
        self.context.data['selection']=self.session.data.get('selection')
        pending=self.session.data.get('pending') or {}
        if (pending.get('action') or [None])[0]=='challenge_queue':
            # 2026-11-19 17:47 account1: a queue saved before a restart timed out on
            # the first frame, before the quota-dialog OCR could answer. Observe anew.
            pending['at']=time.monotonic();self.session.save()
        # A persisted action is never resent. The first fresh verified screen
        # may acknowledge it; otherwise the bounded pending guard stops input.
    STALE_MATCH_SECONDS=40*60
    def retire_old_saved_match(self):
        """2026-11-19: a match saved before a PC shutdown cannot still be live
        hours later (one challenge match never lasts 40 minutes). Its age is the
        reservation time, or for older saves the last settled match's end."""
        current=self.session.data.get('current')
        if not current:return False
        started=current.get('reserved_at')
        if started is None:
            ended=[m.get('ended') for m in self.session.data.get('matches',[]) if m.get('ended')]
            if not ended:return False
            from datetime import datetime
            try:started=datetime.fromisoformat(ended[-1]).timestamp()
            except ValueError:return False
        if time.time()-float(started)<self.STALE_MATCH_SECONDS:return False
        self.session.data.setdefault('interrupted_matches',[]).append(
            {**current,'retired':'saved_match_too_old','at':time.time()})
        self.session.data.update(current=None,pending=None,phase='ready',selection=None)
        self.session.data.pop('reader_state',None);self.session.save()
        logging.getLogger('swmanager').info('%s challenge: saved match %s retired (older than %d min)',
                                            self.session.data['account'],current.get('id'),self.STALE_MATCH_SECONDS//60)
        return True
    def notice_pending(self):
        """A quota/end dialog OCR is running or finished less than 5 s ago."""
        n=getattr(self,'notices',None)
        return bool(n and (getattr(n,'job',None) is not None or time.monotonic()-getattr(n,'started',0)<5))
    # Screens that can never be inside a challenge match.
    OUTSIDE_MATCH_ROUTES={'rta_open_world','rta_deselect_village','rta_open_building','rta_choose_world','rta_open_tab'}
    def retire_if_outside_match(self,im,f):
        """2026-11-19 08:24: the PC was shut down mid-match; after boot the saved
        match (and the reader's combat state) made the village read as a pending
        turn, so the account stayed owned and a queued Arena request never ran.
        Two consecutive village/world-map/arena-choice frames prove that match
        is over. It is kept as interrupted (not counted as a result)."""
        try:route=self.entry.describe(im)
        except Exception:route=None
        if not route or route.get('action') not in self.OUTSIDE_MATCH_ROUTES:
            self.outside_frames=0;return False
        self.outside_frames=getattr(self,'outside_frames',0)+1
        if self.outside_frames<2:time.sleep(.3);return True
        current=self.session.data['current']
        self.session.data.setdefault('interrupted_matches',[]).append(
            {**current,'retired':'outside_match_screen','route':route['action'],'at':time.time()})
        self.session.data.update(current=None,pending=None,phase='ready',selection=None)
        self.context.data['selection']=None
        if hasattr(self.reader,'combat'):self.reader.combat=False
        if hasattr(self.reader,'last_stage'):self.reader.last_stage=None
        self.session.save();self.evidence(im,f,'stale_match_retired');self.outside_frames=0
        logging.getLogger('swmanager').info('%s challenge: saved match %s retired (screen is %s)',
                                            self.session.data['account'],current.get('id'),route['action'])
        return True
    def capture(self):
        self.owner.check();im=self.device.capture();at=time.monotonic()
        if self.session.data['current']:
            self.context.budget.data['pending']={'id':self.session.data['current']['id']}
        else:self.context.budget.data['pending']=None
        special=getattr(self.vision,'special',None)
        f=(self.vision.run_end(im) or self.vision.result(im) or self.vision.lobby(im)
           or (special(im) if special else None) or self.reader.describe(im,at))
        current=self.session.data['current']
        queued=(self.session.data.get('pending') or {}).get('action',[None])[0]=='challenge_queue'
        if ((not current or current.get('before_lives')==1 or queued) and f.get('stage') in ('unknown','animation')
                or queued and f.get('stage')=='challenge_lobby'):
            # 2026-11-19 17:33 account1: the challenge lobby stays readable behind
            # the '도전 가능 횟수 모두 사용' dialog, so a queue waited 120 s and stopped.
            f=self.notices.check(im) or f
        if f.get('stage')=='result' and f.get('result') in ('victory','defeat','draw'):
            # Design 25 §15.2 (2026-11-25): challenge / SWC results come from this vision, not from
            # the World Arena adapter, so the match log got its win/loss line only 2 times in 18.
            publisher=getattr(self.reader,'threat_publisher',None)
            if publisher is not None:publisher.finish(f['result'])
        if f.get('stage') in ('result','challenge_end_notice','challenge_run_end','swc_preban'):  # PRE-BAN needs the match id too (20:52 KeyError)
            f.update(match_id=current['id'] if current else self.session.data['request_id']+':past-result',account=self.session.data['account'])
        if not current and self.entry and f.get('stage') in ('unknown','lobby'):
            pil=im.convert('RGB').resize((1000,562))
            button=self.vision.entry_button(pil,self.reader.vision)
            if button:
                f={'stage':'challenge_entry','stage_id':'open_'+self.mode,'verified':True,
                   'controls':{'entry':[round(im.width*button[0]/1000),round(im.height*button[1]/562)]}}
            else:
                route=self.entry.describe(im)
                if route and route.get('xy'):
                    x,y=route['xy'];f={'stage':'challenge_entry','stage_id':route['action'],'verified':True,
                         'controls':{'entry':[round(im.width*x/1000),round(im.height*y/562)]}}
        if self.on_frame:self.on_frame(im,f,self.session.data)
        self.session.data['reader_state']={key:getattr(self.reader,key,None) for key in
            ('turn_number','turn_actor','own_turn','turn_form','last_turn_timer','last_stage','committed','final_roster')}
        return im,at,f
    def after_swc_match(self):
        """Pick-order log line, CSV reports and fresh SWC stats after each SWC match."""
        from .swc_draft import append_pick_log,export_report
        try:
            match=self.session.data['matches'][-1]
            reasons=self.session.data.pop('swc_pick_reasons',None)
            if reasons:match.setdefault('draft',{})['pick_reasons']=reasons;self.session.save()
            append_pick_log(self.session.path,match,self.session.data['account'])
            names={}
            try:names=json.loads((self.root/'profiles/templates/swc/pool.json').read_text(encoding='utf8'))['names']
            except (OSError,ValueError,KeyError):pass
            export_report(Path(self.session.path).parent,names)
            self.planner.swc.refresh()
        except Exception:
            logging.getLogger('swmanager').exception('%s swc match log failed',self.session.data.get('account'))
    def note_draft(self,f):
        """2026-11-20: per-match draft for mode statistics (SWC kept apart):
        our 5 picks, the opponent's 5, our ban, the opponent's ban, our leader."""
        current=self.session.data.get('current')
        if not current or not f.get('verified'):return
        draft=current.setdefault('draft',{});changed=False
        if f.get('stage') in ('pick','opponent_pick','ban'):
            # Pick order: each confirmed own pick and each opponent slot once, as it appears.
            seq=draft.setdefault('sequence',[]);ids=f.get('monster_ids') or {}
            seen_own={e['id'] for e in seq if e['side']=='own'};seen_opp={e['slot'] for e in seq if e['side']=='opp'}
            for m in f.get('own') or []:
                if m not in seen_own:seq.append({'n':len(seq)+1,'side':'own','id':m});seen_own.add(m);changed=True
            for slot in f.get('opponent') or []:
                if slot not in seen_opp:
                    seq.append({'n':len(seq)+1,'side':'opp','slot':slot,'id':ids.get(slot)});seen_opp.add(slot);changed=True
            for e in seq:
                if e['side']=='opp' and not e.get('id') and ids.get(e['slot']):e['id']=ids[e['slot']];changed=True
        if f.get('stage')=='ban' and len(f.get('own') or [])==5:
            # 2026-11-21: the ban's red mark hides the selected portrait, so its
            # identity is missing on the confirm frame and our_ban was left empty
            # (17/57 SWC matches) - the banned monster then counted as fielded.
            # Slot identities seen earlier in this match fill the hidden slot.
            slots=draft.setdefault('slot_ids',{})
            for e in draft.get('sequence',[]):
                if e.get('side')=='opp' and e.get('id') and e['slot'] not in slots:slots[e['slot']]=e['id'];changed=True
            for slot,mid in (f.get('monster_ids') or {}).items():
                if mid and slots.get(slot)!=mid:slots[slot]=mid;changed=True
            ids={**slots,**{k:v for k,v in (f.get('monster_ids') or {}).items() if v}}
            opp=[ids.get(f'opponent:{i}') for i in range(5)]
            update={'own':list(f['own']),'opponent':opp if all(opp) else draft.get('opponent',[])}
            if f.get('selected_ban') in ids:update['our_ban']=ids[f['selected_ban']]
            if any(draft.get(k)!=v for k,v in update.items()):draft.update(update);changed=True
        elif f.get('stage')=='leader' and f.get('remaining') and draft.get('own'):
            remaining=list(f['remaining'])
            update={'remaining':remaining,'their_ban':next((m for m in draft['own'] if m not in remaining),None)}
            if f.get('selected_leader'):update['leader']=f['selected_leader']
            if any(draft.get(k)!=v for k,v in update.items()):draft.update(update);changed=True
        if changed:self.session.save()
    def close(self):
        """Release the account lock (a stopped runner kept it: every retry then
        failed with PermissionError, 2026-11-20 18:16)."""
        try:
            lock=getattr(self,'lock_file',None)
            if lock and not lock.closed:lock.close()
        except OSError:pass
    def evidence(self,im,f,event):
        self.seq+=1;name=f'{time.time_ns()}-{self.seq}'
        folder=self.out/self.session.data['account']/day();folder.mkdir(parents=True,exist_ok=True)
        im.save(folder/(name+'.jpg'),quality=85)
        context={k:self.session.data.get(k) for k in ('account','request_id','current','pending','phase','selection','ban_intent')}
        context['completed']=len(self.session.data['matches']);context['continuous']=self.session.data['limit'] is None
        (folder/(name+'.json')).write_text(json.dumps({'event':event,'frame':f,'session':context},ensure_ascii=False,indent=2),encoding='utf8')
    def send(self,action,p,im,f):
        try:
            with getattr(self.owner,'transaction',nullcontext)():
                self.owner.check()
                if action[0]=='scroll_pool':
                    try:self.device.swipe(p[0],p[1])
                    except DeviceError as swipe_error:
                        # 2026-11-20 20:34 account2: one failed ADB swipe stopped the
                        # whole SWC run. A pool scroll commits nothing in the game.
                        self.session.data['pending']=None;self.session.save()
                        self.evidence(im,f,{'scroll_failed':action,'reason':str(swipe_error)})
                        return False
                else:self.device.tap(tuple(p))
        except Exception as exc:
            if not expired_before_send(exc):raise
            self.session.data['pending']=None
            if action[0]=='challenge_queue':self.session.data.update(current=None,phase='ready')
            if action[0]=='skill':
                # 23:28/23:30: an aged frame rejected the skill tap before it was
                # sent, but the kept selection waited for a selection that never
                # came. Nothing was sent, so the planner decides and sends again.
                self.context.data['selection']=None;self.session.data['selection']=None
            self.session.save();self.evidence(im,f,{'rejected_before_send':action,'reason':str(exc)})
            return False
        # Slow image encoding belongs after touch-down. The durable pending
        # reservation was saved before send, so uncertain input stays blocked.
        if action[0]=='confirm_ban':self.session.data['ban_confirm_sent']=f['match_id'];self.session.save()
        self.evidence(im,f,{'input':action,'point':p,'sent':True})
        print('입력',action,flush=True);return True
    def run(self,seconds=None):
        while seconds is None or time.monotonic()-self.started<seconds:
            base_allow=getattr(self.owner,'allow_queue',lambda:True)
            allow=lambda:base_allow() and not getattr(self,'exhausted',False)
            im,at,f=self.capture();stage=f['stage'];pending=self.session.data['pending']
            self.note_draft(f)
            # 2026-11-19 17:06 account3: an exit run returned on the transition
            # frame right after closing a leftover result, leaving the run-end
            # overlay on screen. While leftovers are being closed, continue to the lobby.
            if (not self.session.data['current'] and not allow() and not self.session.data.get('closing_unowned_run_end')
                    and stage not in ('challenge_lobby','challenge_exhausted','challenge_run_end','result')):return
            evidence_key=(stage,f.get('stage_id'),f.get('actor_com2us_id'),tuple(sorted(f.get('ready_skills',{}).items())))
            if evidence_key!=getattr(self,'last_evidence_key',None):
                self.evidence(im,f,'observed_stage_or_turn');self.last_evidence_key=evidence_key
            if stage!=self.last_stage:
                print(stage,flush=True);self.last_stage=stage;self.last_progress=time.monotonic()
            if stage=='challenge_exhausted':
                current=self.session.data['current']
                if current and not current.get('entered') and pending and pending['action'][0]=='challenge_queue':
                    self.session.data.setdefault('unused_queues',[]).append(current)
                    self.session.data.update(current=None,pending=None);pending=None
                if self.session.data['current']:raise RuntimeError('도전 소진 안내와 진행 경기 기록 확인 필요')
                # 2026-11-19 user: attempts used up -> close it, leave the challenge and
                # hand the account back to normal management (energy/wings/red energy).
                if not getattr(self,'exhausted',False):
                    self.exhausted=True;self.quota_taps=0
                    self.session.data.update(phase='exhausted',halt_reason=f.get('text'),exhausted_day=day());self.session.save()
                    self.evidence(im,f,'quota_exhausted')
                p=f.get('controls',{}).get('confirm_quota')
                self.quota_taps=getattr(self,'quota_taps',0)+1
                if p and self.quota_taps<=3:
                    self.send(('confirm_quota',None),p,im,f);time.sleep(1);continue
                if not allow():
                    p=f.get('controls',{}).get('confirm_quota')
                    if p and self.send(('confirm_quota',None),p,im,f):continue
                    return
                self.session.data.setdefault('quota_wait_day',day())
                self.session.data.update(phase='waiting_reset',halt_reason=f.get('text'));self.session.save()
                if day()==self.session.data['quota_wait_day']:
                    if not allow():return
                    self.owner.check();time.sleep(1);continue
                if f.get('controls',{}).get('confirm_quota'):
                    self.send(('confirm_quota',None),f['controls']['confirm_quota'],im,f)
                    self.session.data.pop('quota_wait_day',None);self.session.save();continue
                raise RuntimeError('초기화 후 도전 안내 닫기 위치 확인 필요')
            if stage=='challenge_entry':
                key=f['stage_id']
                if self.entry_gate and self.entry_gate['key']==key:
                    if time.monotonic()-self.entry_gate['at']>20:raise RuntimeError('챌린지 이동 화면 전환 확인 필요')
                    time.sleep(.2);continue
                fresh,t,f2=self.capture()
                if f2.get('stage_id')!=key or not f2.get('verified'):continue
                if self.send(('entry',None),f2['controls']['entry'],fresh,f2):
                    self.entry_gate={'key':key,'at':time.monotonic()};self.navigate_since=time.monotonic()
                continue
            if stage=='challenge_end_notice':
                current=self.session.data['current']
                if current and current.get('before_lives')==1:
                    self.session.settle('defeat','verified_run_end_notice')
                    ends=self.session.data.setdefault('run_end_notices',[])
                    if current['id'] not in ends:ends.append(current['id']);self.session.save()
            if stage=='result' and f.get('verified') and not self.session.data['current']:
                # 2026-11-19 14:03 account3: a leftover result (its match already
                # retired) blocked the entry. Close it only; nothing is counted.
                if not self.session.data.get('closing_unowned_run_end'):
                    self.session.data['closing_unowned_run_end']=True;self.session.save()
            if stage=='challenge_run_end':
                if self.session.data['current']:
                    self.session.settle('defeat','verified_run_end_overlay')
                else:self.session.data['closing_unowned_run_end']=True;self.session.save()
                if not pending:
                    seen=getattr(self,'run_end_seen',None) or time.monotonic();self.run_end_seen=seen
                    if time.monotonic()-seen<RUN_END_SETTLE_SECONDS:time.sleep(.2);continue
            else:self.run_end_seen=None
            if stage=='challenge_lobby' and f.get('swc'):
                # 2026-11-20 SWC lobby: 20 entries a day, no lives. Queue while entries remain.
                if not f.get('verified'):time.sleep(.2);continue
                if pending and pending['action'][0]=='challenge_queue':
                    if time.monotonic()-pending['at']>120:raise RuntimeError('SWC 매칭 확인 시간 초과')
                    time.sleep(.25);continue
                current=self.session.data['current']
                if current and not any(m['id']==current['id'] for m in self.session.data['matches']):
                    if current.get('entered'):
                        self.session.data.setdefault('interrupted_matches',[]).append({**current,'retired':'lobby_without_result','at':time.time()})
                        self.evidence(im,f,'swc_result_missing')
                    self.session.data['current']=None
                self.session.lobby();self.context.data['selection']=None
                if f['remaining']==0 or not allow():
                    if f['remaining']==0:self.exhausted=True
                    fresh,_,again=self.capture()
                    if again.get('stage')=='challenge_lobby' and again.get('close_point'):
                        self.send(('leave_challenge',None),again['close_point'],fresh,again)
                    return
                fresh,_,again=self.capture()
                if again.get('stage')!='challenge_lobby' or not again.get('swc'):continue
                self.session.reserve(lives=None)
                self.session.data['pending']={'action':['challenge_queue',None],'at':time.monotonic(),'stage_id':'challenge_lobby','match_id':None}
                self.session.save();self.send(('challenge_queue',None),again['point'],fresh,again);continue
            if stage=='challenge_lobby':
                if not f.get('verified'):time.sleep(.2);continue
                if self.session.reconcile_lives(f.get('lives'),f.get('zero_streak')):
                    self.evidence(im,f,'life_reset_result_reconciliation')
                    self.session.data['pending']=None;pending=None
                if f.get('lives')==3 and f.get('zero_streak') and self.session.data.get('last_lives')==1:
                    self.session.data.setdefault('run_resets',[]).append({'match':(self.session.data.get('current') or {}).get('id'),'day':__import__('rta_challenge.session',fromlist=['day']).day()})
                self.session.data['last_lives']=f['lives']
                if pending and pending['action'][0]=='challenge_queue':
                    if time.monotonic()-pending['at']>120 and not self.notice_pending():raise RuntimeError('챌린지 매칭 확인 시간 초과')
                    time.sleep(.25);continue
                self.session.lobby();self.session.data.pop('closing_unowned_run_end',None);self.context.data['selection']=None
                if self.session.complete:print('챌린지 목표 경기 완료',flush=True);return
                if not allow():
                    fresh,t,again=self.capture()
                    if again.get('stage')=='challenge_lobby' and again.get('close_point'):
                        if not self.send(('leave_challenge',None),again['close_point'],fresh,again):continue
                    return
                # Queue only a directly verified challenge-specific button.
                fresh,_,again=self.capture()
                if again['stage']!='challenge_lobby':continue
                if again.get('lives')==0:
                    # 2026-11-19 14:33 account1: the lobby showed 0 hearts after the
                    # last loss. '경기 시작' opens the next run; an exhausted day
                    # shows the existing quota notice (waiting for the reset).
                    self.session.reserve(lives=None)
                    self.session.data['pending']={'action':['challenge_queue',None],'at':time.monotonic(),'stage_id':'challenge_lobby','match_id':None}
                    self.session.save();self.send(('challenge_queue',None),again['point'],fresh,again);continue
                if again.get('lives') not in (1,2,3):raise RuntimeError('챌린지 목숨 소진: 다음 도전 횟수 확인 필요')
                self.session.reserve(lives=again['lives'])
                self.session.data['pending']={'action':['challenge_queue',None],'at':time.monotonic(),'stage_id':'challenge_lobby','match_id':None}
                self.session.save();self.send(('challenge_queue',None),again['point'],fresh,again);continue
            if pending:
                if pending['action'][0]=='challenge_queue':
                    if stage in ('swc_preban','pick','opponent_pick','ban','leader','turn','result') and f.get('verified'):  # SWC PRE-BAN comes first (2026-11-20)
                        self.session.data['current']['entered']=True
                        self.session.data['pending']=None;self.session.save()
                    elif time.monotonic()-pending['at']>120:raise RuntimeError('챌린지 매칭 확인 시간 초과')
                    else:time.sleep(.25);continue
                elif pending['action'][0] in ('preban','confirm_preban','preban_tab','preban_popup_ok'):
                    if stage!='swc_preban' or time.monotonic()-pending['at']>=1.0:
                        self.session.data['pending']=None;self.session.save();self.last_progress=time.monotonic()
                    else:time.sleep(.15);continue
                elif pending['action'][0]=='scroll_pool':
                    moved=stage=='pick' and list(f.get('pool_page_ids') or [])!=pending.get('page_ids')
                    if moved or time.monotonic()-pending['at']>=1.5 or stage!='pick':
                        if stage=='pick':self.planner.scrolled(f,pending,moved)
                        self.session.data['pending']=None;self.session.save();self.last_progress=time.monotonic()
                    else:time.sleep(.15);continue
                elif acknowledged(pending,f):
                    self.session.data['pending']=None;self.session.save();self.last_progress=time.monotonic()
                elif (pending['action'][0]=='skill' and pending['action'][1]!=1 and stage=='turn' and f.get('verified')
                        and f.get('own_turn') and f.get('stage_id')==pending['stage_id'] and f.get('match_id')==pending['match_id']
                        and time.monotonic()-pending['at']>=SKILL_SELECTION_GRACE_SECONDS):
                    # Same turn, upper skill still not shown as selected: release it so
                    # the planner can select the verified basic attack (no attack resent).
                    self.evidence(im,f,'skill_selection_unconfirmed')
                    self.session.data['pending']=None;self.session.save()
                elif (pending['action'][0]=='close_run_end' and stage=='challenge_run_end' and f.get('verified')
                        and time.monotonic()-pending['at']>=RUN_END_RETAP_SECONDS
                        and pending.get('taps',1)<RUN_END_MAX_TAPS):
                    fresh,_,again=self.capture()
                    if again.get('stage')!='challenge_run_end' or not again.get('verified'):continue
                    pending.update(at=time.monotonic(),taps=pending.get('taps',1)+1);self.session.save()
                    self.send(('close_run_end',None),point(again,('close_run_end',None)),fresh,again);continue
                elif time.monotonic()-pending['at']>35 and time.monotonic()-self.started>3:
                    # 2026-11-20 18:15 account2 (SWC draft): stopping here let the
                    # game's timer auto-pick/ban and the account left the event. The
                    # game screen is the authority: drop the stale input and decide
                    # again from the fresh frame (a selected item now shows as such).
                    self.evidence(im,f,'unacknowledged_released')
                    unacked=self.session.data.setdefault('unacknowledged',[])
                    unacked.append({'action':pending['action'],'stage_id':pending.get('stage_id'),'at':time.time()})
                    if sum(1 for u in unacked[-5:] if time.time()-u['at']<300)>=5:
                        raise RuntimeError('챌린지 입력 반영 미확인 5회: 중복 입력 중단')
                    self.session.data['pending']=None;self.session.save();continue
                else:time.sleep(.15);continue
            if (self.session.data['current'] and not self.session.data['pending'] and self.entry
                    and stage in ('unknown','animation','turn_pending') and self.retire_if_outside_match(im,f)):
                continue
            if not self.session.data['current'] and not self.session.data.get('closing_unowned_run_end'):
                # 입장 경로(마을→월드→건물→챌린지) 탭 직후에는 화면 전환 중이라
                # 미확인/연출 화면이 잠깐 보인다. 경기 화면이 아닌 동안은 기다리고,
                # 경기 화면(pick/ban/turn 등)이 출처 없이 보일 때만 중단한다.
                if self.entry and stage in ('unknown','animation','lobby'):
                    if self.navigate_since is None:self.navigate_since=time.monotonic()
                    if time.monotonic()-self.navigate_since<ENTRY_TRANSITION_SECONDS:
                        time.sleep(.3);continue
                    self.evidence(im,f,'entry_transition_timeout')
                    raise RuntimeError('챌린지 입장 화면 이동 확인 필요')
                raise RuntimeError('챌린지 경기 출처가 확인되지 않았습니다.')
            self.navigate_since=None
            if stage=='result' and f.get('verified') and self.session.data['current']:
                if self.session.settle(f['result']):
                    print('정산',len(self.session.data['matches']),f['result'],flush=True);self.evidence(im,f,'result')
            action=self.planner.choose(f)
            if action:
                fresh,t,f2=self.capture()
                if f2.get('stage_id')!=f.get('stage_id') or f2.get('actor_id')!=f.get('actor_id') or f2.get('match_id')!=f.get('match_id'):continue
                p=point(f2,action)
                if not p or time.monotonic()-t>1:continue
                if action[0]=='target' and f2.get('selected_skill')!=(self.context.data.get('selection') or {}).get('slot'):continue
                if action[0]=='target':
                    # 2026-11-20 21:23 account1: the target was decided on a frame that
                    # read a 6% enemy as 34%; the fresh frame before the tap showed 6%
                    # but only the selected skill was rechecked. Aim on the fresh frame.
                    again=self.planner.choose(f2)
                    if again and again[0]=='target' and again!=action:
                        q=point(f2,again)
                        if q:action,p=again,q
                self.session.data['pending']={'action':list(action),'at':time.monotonic(),'stage_id':f2['stage_id'],'match_id':f2['match_id']}
                if action[0]=='scroll_pool':self.session.data['pending']['page_ids']=list(f2.get('pool_page_ids') or [])
                self.session.data['selection']=self.context.data.get('selection');self.session.save()
                if self.send(action,p,fresh,f2):self.last_progress=time.monotonic()
            elif time.monotonic()-self.last_progress>180:
                self.evidence(im,f,'stalled');raise RuntimeError('챌린지 미확인 화면: 입력 중단')
            time.sleep(.15)
        raise RuntimeError('챌린지 검증 실행시간 종료')


class SwcVision(ChallengeVision):
    """SWC Special Battle (2026-11-20 ~ 12-06, 20 matches/day). Screen anchors
    are registered from real frames in profiles/templates/swc/rules.json."""
    def __init__(self,root):
        self.root=Path(root);folder=self.root/'profiles/templates/swc'
        self.rules=json.loads((folder/'rules.json').read_text(encoding='utf8')) if (folder/'rules.json').exists() else {}
        self.refs={}
        for rule in self.rules.values():
            for a in rule.get('anchors',[]):
                if a['file'] not in self.refs:
                    self.refs[a['file']]=np.asarray(Image.open(folder/a['file']).convert('RGB').resize((1000,562)),np.float32)
    def hit(self,a,name):
        rule=self.rules.get(name)
        if not rule:return False
        for anchor in rule['anchors']:
            x,y,x2,y2=anchor['roi'];r=self.refs[anchor['file']][y:y2,x:x2]
            if float(np.abs(a[y:y2,x:x2]-r).mean())>anchor.get('max_diff',12):return False
        return True
    def entry_button(self,pil,world_vision):
        a=np.asarray(pil,np.float32)
        if self.hit(a,'world_lobby_swc'):return tuple(self.rules['world_lobby_swc']['xy'])
        return None
    def run_end(self,image):return None
    _preban=None
    def special(self,image):
        """SWC PRE-BAN (2026-11-20 20:31 real frame): '밴 몬스터를 선택하세요' — one
        monster neither side may use. Tiles are identified with the catalog matcher;
        a dimmed or red-marked tile is unavailable (the opponent banned it first)."""
        a=self.small(image)
        if not self.hit(a,'swc_preban'):return None
        rule=self.rules['swc_preban'];g=rule['tiles']
        key=a[100:340,100:820:8].tobytes()
        recent=self._preban and time.monotonic()-self._preban[2]<20
        if self._preban and (self._preban[0]==key or recent):tiles=self._preban[1]
        else:
            from rta_local.portrait import DenseCatalogPortraits
            if not hasattr(self,'dense'):self.dense=DenseCatalogPortraits(self.root/'data-reference/swarfarm')
            full=np.asarray(image.convert('RGB').resize((1920,1080)))
            tiles={};bright=[]
            for y in g['rows']:
                for c in range(g['cols']):
                    x=g['x0']+g['dx']*c;tile=full[y:y+g['size'],x:x+g['size']]
                    if tile.std()<20:continue
                    mid=self.dense.identify(np.ascontiguousarray(tile))
                    corner=tile[90:140,90:140].astype(float);r,gg,b=corner[...,0],corner[...,1],corner[...,2]
                    red=float(((r>60)&(r>2.2*gg)&(r>2.2*b)).mean())
                    level=float(tile.mean());bright.append(level)
                    if mid:tiles[mid]={'point':[round((x+g['size']/2)*image.width/1920),round((y+g['size']/2)*image.height/1080)],'level':level,'red':red}
            median=float(np.median(bright)) if bright else 0
            for t in tiles.values():t['available']=t['red']<=.15 and t['level']>=.6*median
            self._preban=(key,tiles,time.monotonic())
        scale=lambda p:[round(image.width*p[0]/1000),round(image.height*p[1]/562)]
        return {'stage':'swc_preban','stage_id':'swc_preban','verified':True,
                'preban_tiles':{k:v for k,v in tiles.items()},
                'controls':{'preban':{k:v['point'] for k,v in tiles.items() if v['available']},
                            'confirm_preban':scale(rule['confirm']),'preban_tab':scale(rule['fire_tab']),
                            'preban_popup_ok':scale(rule.get('popup_ok',[500,352]))}}
    _result=None
    def result(self,image):
        """SWC result (2026-11-20 17:22 real frame): 'SWC 스페셜 배틀' caption under
        VICTORY/DEFEATED. Our side is the left panel; its 승점 change sign decides
        the result (OCR), the DEFEATED word picture confirms a loss."""
        import re
        a=self.small(image)
        if not self.hit(a,'swc_result'):return None
        key=a[300:330,250:400].tobytes()
        if self._result and self._result[0]==key:verdict=self._result[1]
        else:
            verdict=None
            try:
                from swmanager.daily_missions import ocr_lines
                ours=theirs=None
                for line in ocr_lines(image.convert('RGB').resize((1000,562))):
                    words=line.get('words') or []
                    cx=(sum(w['x']+w['width']/2 for w in words)/len(words)) if words else 0
                    # 2026-11-22 14:59 account1: a bonus showed '1055(+15+1)' and OCR read the
                    # pluses as '十' -> no verdict, stuck on VICTORY. Normalize look-alikes and
                    # take the first signed number inside the bracket (bonus terms ignored).
                    # 2026-11-24 19:12 account2/account3: the plus read as '춘'/'훼' ('1173(춘8)',
                    # '1114(훼4+1)') -> unverified, the close tap was never sent and both stopped
                    # after 180 s. Any other character is 'unknown' and the opponent's panel
                    # (always the opposite sign) decides; a minus look-alike stays a loss.
                    text=line.get('text','').replace(' ','').translate(SIGN_LOOKALIKES)
                    m=re.search(r'\(([^\d)]?)(\d+)',text)
                    if not m:continue
                    sign=m.group(1)
                    sign='-' if sign in MINUS_LIKE else '+' if sign in ('+','') else '?'
                    read=(sign,m.group(2))
                    if cx<500 and ours is None:ours=read
                    elif cx>=500 and theirs is None:theirs=read
                if ours and ours[0]!='?':
                    verdict='defeat' if ours[0]=='-' else 'draw' if ours[1]=='0' else 'victory'
                elif ours and theirs and theirs[0]!='?' and theirs[1]!='0':
                    verdict='victory' if theirs[0]=='-' else 'defeat'
            except Exception:verdict=None
            word=self.rules['swc_result']['defeat_word'];x,y,x2,y2=word['roi']
            defeat_word=float(np.abs(a[y:y2,x:x2]-self.refs[word['file']][y:y2,x:x2]).mean())<=word['max_diff']
            if verdict is None and defeat_word:verdict='defeat'
            if verdict=='victory' and defeat_word:verdict=None   # disagreement: never guess
            if verdict is not None:self._result=(key,verdict)   # an unread frame is read again
        if verdict is None:return {'stage':'result','stage_id':'result','verified':False}
        c=self.rules['swc_result']['close']
        return {'stage':'result','stage_id':'result','verified':True,'result':verdict,'result_source':'swc_result_panel',
                'controls':{'close_result':[round(image.width*c[0]/1000),round(image.height*c[1]/562)]}}
    def lobby(self,image):
        """SWC lobby (2026-11-20 17:02 real frame): banner + '경기 시작', remaining 'N/20' by OCR."""
        a=self.small(image)
        if not self.hit(a,'swc_lobby'):return None
        rule=self.rules['swc_lobby'];scale=lambda p:[round(image.width*p[0]/1000),round(image.height*p[1]/562)]
        remaining=self.remaining(image)
        return {'stage':'challenge_lobby','swc':True,'verified':remaining is not None,'remaining':remaining,
                'point':scale(rule['start']),'close_point':scale(rule['close'])}
    _remaining=None
    def remaining(self,image):
        import re
        from swmanager.daily_missions import ocr_lines
        # 2026-11-20 21:22 account2: the cache key was the static banner, not the
        # 'N/20' counter (x 790-900, y 135-165 at 1000x562), so a stale count queued
        # with no ticket left ('SWC 스페셜 배틀 출전권이 부족합니다').
        key=self.small(image)[135:165,790:900].tobytes()
        if self._remaining and self._remaining[0]==key:return self._remaining[1]
        try:text=' '.join(l.get('text','') for l in ocr_lines(image.convert('RGB').resize((1000,562))))
        except Exception:text=''
        m=re.search(r'(?<!\d)(\d{1,2})\s*/\s*20(?!\d)',text)
        value=int(m.group(1)) if m and 0<=int(m.group(1))<=20 else None
        self._remaining=(key,value);return value


MODES={'challenge':{'profile':'profiles/world-arena-challenge.json','vision':ChallengeVision},
       'swc':{'profile':'profiles/world-arena-swc.json','vision':SwcVision}}
