"""Shared, bounded handling for the verified exploration-pause start dialog."""
import time

POPUP='battle_continue_confirm'
NO_INPUT={'windows_user_active','windows_focus_changed','windows_geometry_changed','windows_window_obscured',
          'windows_frame_expired','windows_fresh_capture_required','windows_emergency_stop'}

def remember_facts(image,directory):
    """Read the registered daily checkbox only inside a verified start dialog."""
    import numpy as np,cv2
    from PIL import Image
    from pathlib import Path
    normalized=image.convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
    root=Path(directory)/'templates/live'
    try:empty=np.asarray(Image.open(root/'continue_remember_empty.png').convert('RGB'),dtype=float)
    except OSError:return {'remember_state':'unknown'}
    def score(a,b):
        return max(1-np.abs(a-b).mean()/255,1-np.abs(cv2.GaussianBlur(a,(3,3),0)-cv2.GaussianBlur(b,(3,3),0)).mean()/255)
    # 2026-12-15 22:38 account2 (user "담번에 발생하면 너가 7일닫기누르고 돌리도록"): the game changed the label to
    # '7일간 다시 보지 않기' (shorter), so the square moved 9 px right and the old label never matched; the
    # dungeon start paused twice (battle_continue_checkbox_unverified). Each label carries its own square.
    box=None
    for name,area,square in (('continue_remember_label.png',(420,280,616,304),(388,281,411,304)),
                             ('continue_remember_label_7d.png',(428,280,600,304),(397,281,420,304))):
        try:label=np.asarray(Image.open(root/name).convert('RGB'),dtype=float)
        except OSError:continue
        if score(np.asarray(normalized.crop(area),dtype=float),label)>=.97:box=square;break
    if box is None:return {'remember_state':'unknown'}
    def classify(crop):
        a=np.asarray(crop,dtype=float)
        # Left corners/bottom frame cannot be replaced by a free-floating tick.
        border=np.zeros((23,23),dtype=bool);border[0:4,0:4]=True;border[19:23,0:5]=True;border[20:23,3:18]=True
        if np.abs(a[border]-empty[border]).mean()>24:return 'unknown'
        ink=(a[...,0]>180)&(a[...,1]>140)&((a[...,2]<a[...,0]*.85)|(a.min(2)>175))
        ink[:4]=False;ink[19:]=False;ink[:,:4]=False;ink[:,20:]=False
        # A checked V needs both its lower bend and rising right stroke.
        if (14<=ink.sum()<=120 and ink[9:19,4:11].sum()>=3
                and ink[11:20,8:14].sum()>=3 and ink[3:14,13:22].sum()>=4):return 'checked'
        if ink.sum()<=2 and score(a,empty)>=.975:return 'unchecked'
        return 'unknown'
    normal=normalized.crop(box)
    bounds=[v*image.size[i%2]/(1000,562)[i%2] for i,v in enumerate(box)]
    native=image.convert('RGB').transform((23,23),Image.Transform.EXTENT,bounds,Image.Resampling.BICUBIC)
    a,b=classify(normal),classify(native)
    return {'remember_state':a if a==b else 'unknown','remember_xy':[(box[0]+box[2])/2,(box[1]+box[3])/2]}


def verified(o):return o.state==POPUP and o.facts.get('confirmed') in (True,'true','1')

def pending(w):return bool(w.battle_continue_gate.get('sent'))

def save(w,value):
    w.store.flag(w.id,'battle_continue_input',value);w.battle_continue_gate=value

def handle(w,o,now):
    gate=w.battle_continue_gate
    s=o.state
    if s!=POPUP:
        if gate:
            resolved=s in {'running','finished','sold','dimension_running','dimension_finished','dimension_shortage',
                          'energy_required','charge_method','shop','dungeon_energy_notice','dungeon_other_energy_notice'}
            if gate.get('choice')=='no':
                resolved=resolved or s in {'restart','dungeon_restart','dimension_preparation','dimension_list','dungeon_list','dungeon_world','dungeon_home'}
            if resolved:save(w,{})
            elif gate.get('choice')=='yes' and s in {'restart','dungeon_restart','dimension_preparation'}:
                if time.time()-gate['at']>30:w.pause('battle_continue_unverified')
                return True # A preparation flash cannot authorize another start.
        return False
    if not verified(o):return True
    if (w.cfg['mode']!='live' or w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
            or w.store.flag(w.id,'manual_pause') or w.operation or w.store.unresolved(w.id)):return True
    if gate.get('sent'):
        if time.time()-gate['at']>30:w.pause('battle_continue_unverified')
        return True # Never replay a sent YES while its outcome is unconfirmed.
    remembered=o.facts.get('remember_state')
    if remembered!='checked':
        stamp=gate.get('checkbox_at') or gate.get('checkbox_wait_at')
        if stamp and time.time()-stamp>15:
            w.pause('battle_continue_checkbox_unverified');return True
        if remembered!='unchecked':
            if not stamp:save(w,{'checkbox_wait_at':time.time()})
            return True
        if gate.get('checkbox_sent'):return True # Never toggle a pending tick back off.
        xy=o.facts.get('remember_xy')
        if not xy:return True
        w.rec.validate_live(w.account.get('sale_conditions_confirmed'),False)
        save(w,{'checkbox_sent':True,'checkbox_at':time.time()})
        try:sent=w.arena_cycle.tap(o,'check_battle_continue_today',xy,now)
        except Exception as exc:
            from .engine import WindowsInputError
            if isinstance(exc,WindowsInputError) and str(exc) in NO_INPUT:save(w,{})
            raise
        if not sent:save(w,{})
        elif hasattr(w.device,'park_pointer'):w.device.park_pointer()
        return True # Confirmation must use a separate fresh, checked frame.
    d=w.dimension_cycle
    # This dialog starts a repeat/dimension dungeon, never a Trial battle.
    # Even an enabled Trial's stop request belongs to its own route. Explicit
    # cross-mode changes are owned by activity, not by another mode's flags.
    cancel=bool(w.activity.active or d.exiting or (d.active and (d.task.get('inspect_only') or not d.task.get('inflight')))
                or (w.remote_ticket and w.remote_ticket['action']=='purchase'))
    choice='no' if cancel else 'yes'
    signal=w.rec.profile.get('signals',{}).get('battle_continue_'+choice,{})
    box=signal.get('roi');size=signal.get('sample_size') or w.rec.profile.get('size')
    if not box or not size:w.pause('battle_continue_controls_missing');return True
    xy=[(box[i]+box[i+2])/2*(1000,562)[i]/size[i] for i in range(2)]
    w.rec.validate_live(w.account.get('sale_conditions_confirmed'),False)
    save(w,{'sent':True,'choice':choice,'at':time.time(),'remember_checked':True})
    try:sent=w.arena_cycle.tap(o,'cancel_battle_continue' if cancel else 'confirm_start',xy,now)
    except Exception as exc:
        from .engine import WindowsInputError
        if isinstance(exc,WindowsInputError) and str(exc) in NO_INPUT:save(w,{})
        raise
    if not sent:save(w,{});return True
    w.expected=None
    if d.active:
        d.task.pop('unknown_since',None)
        if cancel:d.task['inflight']=False
        d.save()
    if hasattr(w.device,'park_pointer'):w.device.park_pointer()
    return True
