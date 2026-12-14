"""Recognized post-update screens; never enroll accounts or purchase anything."""
import json
import logging
import time
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

LOG=logging.getLogger(__name__)

class StartupVision:
    def __init__(self,directory):
        root=Path(directory)/'templates/startup'
        path=root/'anchors.json'
        self.specs=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
        self.templates={n:np.asarray(Image.open(root/(n+'.png')).convert('RGB'),dtype=np.float32) for n in self.specs}

    def facts(self,image,normalized=None):
        if not self.specs:return {}
        im=normalized if normalized is not None else image.resize((1000,562),Image.Resampling.LANCZOS)
        def hit(n):
            spec=self.specs[n];x1,y1,x2,y2=spec['roi'];m=3
            a=np.asarray(im.crop((x1-m,y1-m,x2+m,y2+m)).convert('RGB'),dtype=np.float32)
            t=self.templates[n];h,w=t.shape[:2]
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
            a=a[y:y+h,x:x+w]
            return max(1-float(abs(a-t).mean())/255,
                1-float(abs(cv2.GaussianBlur(a,(3,3),0)-cv2.GaussianBlur(t,(3,3),0)).mean())/255)>=spec['threshold']
        # 2026-12-07 user: "지금 광고뜬거는 플레이어 광고인데 최초 실행할때만 뜨거든 ? 그때 닫기누르는 로직추가해".
        # MuMu's own ad covers the whole screen (game notice dimmed underneath). Its fixed chrome is the
        # '광고 제거' button + '×' at the top right; only '×' is pressed. '광고 제거' (purchase) and the ad's
        # '다운로드' are never targets. Checked first: the overlay sits on top of every game screen.
        if all(n in self.specs and hit(n) for n in ('player_ad_remove','player_ad_close')):
            return {'state':'startup_player_ad','startup_action':'startup_player_ad_close','startup_xy':[862,73]}
        if all(n in self.specs and hit(n) for n in ('performance_message','performance_today','performance_confirm')):
            checked=hit('performance_checked');empty=hit('performance_empty')
            action='startup_performance_close' if checked else 'startup_performance_today' if empty else ''
            return {'state':'startup_performance_notice',
                    'remember_state':'checked' if checked else 'unchecked' if empty else 'unknown',
                    'startup_action':action,'startup_xy':[500,372] if checked else [400,292]}
        if all(hit(n) for n in ('mail_title','mail_guild','mail_social','mail_close','mail_material')):
            return {'state':'startup_mail','startup_action':'startup_mail_close','startup_xy':[904,84]}
        # 2026-11-22 user: "겜키다가 업데이트 요청화면나오면 업데이트 누르도록". Forced update
        # (2026-11-18: game popup -> Google Play page -> extra data). Only the official
        # store's own Update/Play button is pressed; 'Remove' is a required anchor, never a target.
        if all(n in self.specs and hit(n) for n in ('update_message','update_retry','update_confirm')):
            return {'state':'startup_update_required','startup_action':'startup_update_confirm','startup_xy':[500,339]}
        # 2026-12-14 17:03 다에: after the in-game notice the relaunched game showed a second wording on the title
        # screen ('최신 버전으로 업데이트가 필요합니다. (업데이트가 되지 않을 경우, 단말기를 재부팅 해주세요)', 확인 lower).
        if all(n in self.specs and hit(n) for n in ('update2_message','update2_confirm')):
            return {'state':'startup_update_required','startup_action':'startup_update_confirm','startup_xy':[500,369]}
        # 2026-12-14 17:13 세 계정: the update brought an NPC line on the village ('소환사님, 이제 섬에 미니 게임 광장을
        # 건설할 수 있게 되었어요.', 아이린). Its name plate + the dark dialog band; a tap inside the dialog box advances it.
        if 'npc_irene_name' in self.specs and hit('npc_irene_name'):
            band=np.asarray(im.crop((20,460,980,545)).convert('RGB'),dtype=np.float32).mean()
            if band<90:
                return {'state':'startup_npc_dialog','startup_action':'startup_npc_next','startup_xy':[500,505]}
        # 2026-12-14 17:05 칸다소바: Google Play showed a 'Google Play Pass 사용해 보기' offer over the game page after
        # the update. Only '나중에' (decline) is pressed; '확인해 보기' (the subscription offer) is never a target.
        if all(n in self.specs and hit(n) for n in ('playpass_title','playpass_later')):
            return {'state':'startup_store_promo','startup_action':'startup_store_promo_later','startup_xy':[429,446]}
        def text(n,minimum=.6):
            # White button text shape (IoU): colour averages cannot tell 'Update' from
            # 'Play' on the same blue button (both scored >=.93).
            x1,y1,x2,y2=self.specs[n]['roi'];m=4
            a=np.asarray(im.crop((x1-m,y1-m,x2+m,y2+m)).convert('RGB'),dtype=np.float32)
            white=lambda z:((z[...,0]>200)&(z[...,1]>200)&(z[...,2]>200)).astype(np.float32)
            t=white(self.templates[n]);r=white(a);h,w=t.shape
            best=0.
            for dy in range(r.shape[0]-h+1):
                for dx in range(r.shape[1]-w+1):
                    q=r[dy:dy+h,dx:dx+w];union=np.maximum(q,t).sum()
                    if union:best=max(best,float(np.minimum(q,t).sum()/union))
            return best>=minimum
        if all(n in self.specs and hit(n) for n in ('store_header','store_title','store_remove')):
            if text('store_update'):
                return {'state':'startup_store_update','startup_action':'startup_store_update','startup_xy':[222,255]}
            if text('store_play'):
                return {'state':'startup_store_play','startup_action':'startup_store_play','startup_xy':[222,255]}
            return {'state':'startup_store_wait'}     # downloading/installing: no input
        if all(hit(n) for n in ('data_message','data_wifi','data_yes','data_no')):
            return {'state':'startup_download','startup_action':'startup_download_accept','startup_xy':[412,372]}
        # 2026-11-22 account2: the extra-data dialog gained a 4th line ('다운로드 중에 홈버튼...')
        # and showed '0.02MB'; the size line is left out so any size matches.
        if all(n in self.specs and hit(n) for n in ('data2_wifi','data2_home','data2_yes','data2_no')):
            return {'state':'startup_download','startup_action':'startup_download_accept','startup_xy':[412,371]}
        if all(hit(n) for n in ('notice_today','notice_close','notice_footer')):
            checked=hit('notice_checked')
            # Only a uniform blue, empty interior may authorize ticking. An
            # obscured/hovered checkbox waits rather than toggling a checked box.
            a=np.asarray(im.crop((243,435,253,445)).convert('RGB'),dtype=np.float32)
            empty=bool(a.std(axis=(0,1)).max()<6 and a[...,2].mean()>a[...,0].mean()+10)
            action='startup_notice_close' if checked else 'startup_notice_today' if empty else ''
            return {'state':'startup_notice','remember_state':'checked' if checked else 'unchecked' if empty else 'unknown',
                    'startup_action':action,'startup_xy':[756,440] if checked else [246,440]}
        # 2026-12-09 18:18 account3: 'Touch to Start' fades in and out; the template is the dim phase (0.97-0.99) and
        # the bright phase scored 0.94-0.96, so a relogin waited 3 min on the title. Either phase + both fixed anchors.
        words=hit('title_words') or ('title_words_bright' in self.specs and hit('title_words_bright'))
        if words and hit('title_subtitle') and hit('title_footer'):
            return {'state':'startup_title','startup_action':'startup_start','startup_xy':[500,480]}
        if hit('title_subtitle') and hit('title_footer'):
            return {'state':'startup_loading'}
        return {}


def mailbox_owned(w,state):
    """2026-11-21: the mailbox cycle opens the mailbox on purpose; the login rule
    that closes a launch-time mailbox must not close it under the cycle."""
    cycle=getattr(w,'mailbox_cycle',None)
    # 2026-11-23 17:01 account1: a mailbox the cycle had NOT opened (it was already in its
    # shop phase) was left by both rules -> 'No recovery rule for startup_mail'. Yield
    # only for the mailbox the cycle opened itself.
    return (state=='startup_mail' and bool(cycle and cycle.task.get('enabled'))
            and 'mailbox' in (cycle.task.get('opened') or []))


STORE_OPEN_DELAY=10      # seconds after the update popup's OK before the store is opened by adb
STORE_TIMEOUT=1800       # a store download/install can outlast the normal 15 min login budget
STORE_STATES=('startup_update_required','startup_store_update','startup_store_wait','startup_store_play','startup_store_promo')
UPDATE_SETTLE=30         # 2026-12-14 17:02 다에: the village showed once more right after the notice's OK


def open_store(adb,serial,run=None):
    """Open the official Google Play page of the installed game (no APK, no other app).
    Used only when the game's own update popup did not bring the store up."""
    import re,subprocess
    run=run or subprocess.run
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    out=run([str(adb),'-s',serial,'shell','pm','list','packages','com.com2us.smon'],capture_output=True,timeout=15,
            creationflags=flags).stdout.decode('utf-8','replace')
    found=[l.removeprefix('package:').strip() for l in out.splitlines() if l.startswith('package:')]
    found=[p for p in found if re.fullmatch(r'com\.com2us\.smon\.[A-Za-z0-9_.]+',p)]
    if len(found)!=1:raise ValueError('게임 패키지 확인 필요')
    run([str(adb),'-s',serial,'shell','am','start','-a','android.intent.action.VIEW',
         '-d','market://details?id='+found[0],'-p','com.android.vending'],capture_output=True,timeout=20,creationflags=flags)
    return found[0]


def store_fallback(w,now,adb,serial):
    """After the update popup's OK, a screen that is neither the popup nor the store
    (game closed to the Android home) opens the store page once."""
    at=getattr(w,'update_confirmed_at',None)
    if at is None or getattr(w,'update_store_opened',False) or now-at<STORE_OPEN_DELAY:return False
    w.update_store_opened=True
    try:
        package=open_store(adb,serial)
        LOG.info('%s update: Google Play page opened for %s',w.id,package)
    except Exception as exc:
        LOG.warning('%s update: store page could not be opened: %s',w.id,exc)
    return True


def preflight(w,image,now):
    """Login UI takes precedence over a saved arena/dungeon route after boot."""
    vision=getattr(w.rec,'startup',None)
    if vision is None:return False
    facts=dict(vision.facts(image))
    if facts and mailbox_owned(w,facts.get('state')):
        w._startup_signature=None;w._startup_streak=0;w.startup_route=None
        return False
    if not facts:
        w._startup_signature=None;w._startup_streak=0
        if getattr(w,'update_confirmed_at',None) is not None and not getattr(w,'update_store_opened',False):
            if (w.rec.recognize(image).state not in {'unknown','loading'}
                    and now-w.update_confirmed_at>UPDATE_SETTLE):
                w.update_confirmed_at=None      # the game went on: no store needed
            elif now-w.update_confirmed_at<=UPDATE_SETTLE and w.rec.recognize(image).state not in {'unknown','loading'}:
                # 17:02 다에: one village frame ~2 s after OK (the game had not closed yet) cleared the update and the
                # Chrome/HIVE page that followed paused the account. Wait for the game to close before deciding.
                return True
            else:
                # Keep the login route (and its timeout) alive between the popup and the store.
                store_fallback(w,now,w.cfg.get('adb_executable'),w.account.get('serial'))
                return True
        w.startup_route=None
        return False
    if facts.get('state') in STORE_STATES[1:]:
        w.update_confirmed_at=None;w.update_store_opened=False
    from .vision import Observation
    state=facts.pop('state');signature=json.dumps([state,facts],sort_keys=True)
    w._startup_streak=(getattr(w,'_startup_streak',0)+1 if signature==getattr(w,'_startup_signature',None) else 1)
    w._startup_signature=signature
    w.state=state;w.frame={'state':state,'facts':facts,'evidence':{'startup_preflight':True}}
    w.observed_activity={'state':state,'facts':facts,'updated':time.time()}
    return handle(w,Observation(state,facts,{'startup_preflight':True}),now,stable=w._startup_streak)


def handle(w,o,now,*,stable=None):
    if not o.state.startswith('startup_') or mailbox_owned(w,o.state):
        w.startup_route=None
        return False
    if (w.cfg['mode']!='live' or w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
            or w.store.flag(w.id,'manual_pause')):return True
    if w.operation or w.store.unresolved(w.id):
        w.pause('startup_during_unresolved_operation');return True
    route=getattr(w,'startup_route',None)
    if route is None:route={'since':now,'stage':'','attempts':0,'last':now-10,'tick':now};w.startup_route=route
    if now-route['since']>(STORE_TIMEOUT if o.state in STORE_STATES else 900):w.pause('startup_timeout');return True
    elapsed=max(0,now-route['tick']);route['tick']=now
    if w.remote_ticket:w.remote_ticket['expires']+=elapsed
    # A nonfinancial old navigation expectation cannot expire behind the title.
    w.expected=None
    stage=o.facts.get('startup_action','')
    if not stage:return True
    if route['stage']!=stage:route.update(stage=stage,attempts=0)
    if (w.streak if stable is None else stable)<w.cfg.get('stable_frames',2) or now-route['last']<5:return True
    if route['attempts']>=3:w.pause('startup_route_unverified');return True
    image=w.device.capture()
    fresh=w.rec.startup.facts(image)
    if fresh!={'state':o.state,**o.facts}:return True
    if w.emergency.is_set() or w.stop.is_set() or w.paused.is_set() or w.store.flag(w.id,'manual_pause'):return True
    xy=tuple(round(v*image.size[i]/(1000,562)[i]) for i,v in enumerate(fresh['startup_xy']))
    w.device.tap(xy)
    route['last']=now;route['attempts']+=1;w.streak=0
    w.history.append((time.time(),stage));LOG.info('%s action=%s',w.id,stage)
    if stage=='startup_update_confirm':w.update_confirmed_at=now;w.update_store_opened=False
    if hasattr(w.device,'park_pointer'):w.device.park_pointer()
    return True
