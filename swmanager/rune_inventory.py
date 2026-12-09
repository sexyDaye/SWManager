"""Full inventory settles only existing rewards, then keeps Arena/exploration alive."""
import time
from .dungeons import SUPPORTED_DUNGEONS

FLAG='rune_inventory_hold'
GOAL='rune_inventory_manage'

def task(w):return w.store.flag(w.id,FLAG) or {}
def active(w):
    t=task(w)
    return bool(t.get('enabled') and t.get('phase')!='checking')

def request_recheck(w):
    """Explicit management Resume permits one fresh check, never claims free space."""
    if getattr(w,'cfg',{}).get('mode')!='live':return False
    if (w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
            or w.store.flag(w.id,'manual_pause') or w.operation or w.store.unresolved(w.id)):return False
    t=task(w)
    if not t.get('enabled') or t.get('phase')!='managed':return False
    t.update(phase='checking',recheck_requested_at=time.time())
    w.store.flag(w.id,FLAG,t)
    return True

def auto_recheck_due(w,t):
    """2026-12-06: a managed hold is rechecked once an hour on a stable village frame."""
    minutes=getattr(w,'cfg',{}).get('rune_hold_auto_recheck_minutes',60)
    if not minutes or w.streak<w.cfg.get('stable_frames',2):return False
    last=max(float(t.get('full_seen_at') or 0),float(t.get('recheck_requested_at') or 0),float(t.get('since') or 0))
    return last>0 and time.time()-last>=minutes*60   # a hold of unknown age is left to an explicit Resume

def managed(w):
    t=task(w)
    if t.get('enabled'):
        t.update(phase='managed',home_verified_at=time.time());w.store.flag(w.id,FLAG,t)
    if w.activity.task.get('goal')==GOAL:w.store.flag(w.id,'dungeon_change_pending',False)

def observe(w,o,now):
    if (w.cfg['mode']!='live' or w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
            or w.store.flag(w.id,'manual_pause')):return
    t=task(w)
    if o.state in {'finished','sold'} and o.facts.get('rune_full') in (True,'true','1'):
        if w.streak<w.cfg.get('stable_frames',2):
            paired=w.cfg.get('paired_frame_confirmation',False) and w.cfg.get('stable_frames')==2 and w.streak>=1
            if not paired:return
            fresh=w.rec.recognize(w.device.capture())
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return
            if (w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
                    or w.store.flag(w.id,'manual_pause')):return
        if not t.get('enabled') or t.get('phase')=='checking':
            t.update(enabled=True,phase='settling',since=t.get('since',time.time()),full_seen_at=time.time())
            w.store.flag(w.id,FLAG,t)
        if not w.activity.active and not w.operation and not w.store.unresolved(w.id):
            if w.world_cycle and w.world_cycle.active:w.world_cycle.stop_validation()
            w.activity.request('rune-full-'+w.id,GOAL,lambda *args:None)
    elif (t.get('enabled') and t.get('phase')!='checking' and o.state=='dungeon_home'
          and not w.operation and not w.store.unresolved(w.id)):
        if t.get('phase')!='managed':managed(w)
        elif auto_recheck_due(w,t):
            # 2026-12-06 18:06 account2: space came back but nothing rechecked it for 6 hours
            # (user: "자꾸안이러게 조치좀해"). Same checking as an explicit Resume.
            if request_recheck(w):
                t=task(w);t['auto_recheck_at']=time.time();w.store.flag(w.id,FLAG,t)
                import logging
                logging.getLogger('swmanager').info('%s rune hold: hourly automatic recheck (no space assumed)',w.id)
    elif (t.get('enabled') and t.get('phase') in {'managed','checking'} and o.state=='running'
          and o.facts.get('battle_supported') is True
          and o.facts.get('dungeon') in SUPPORTED_DUNGEONS
          and not w.operation and not w.store.unresolved(w.id)
          and w.streak>=w.cfg.get('stable_frames',2)):
        # Only an actual supported normal battle proves restart succeeded.
        # Home/energy/sale and an explicit recheck never prove capacity alone.
        t.update(enabled=False,phase='resumed',resumed_at=time.time());w.store.flag(w.id,FLAG,t)
