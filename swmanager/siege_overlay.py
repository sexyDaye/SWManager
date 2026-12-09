"""Dismiss verified siege-end pages in order; preserve the underlying task."""
import time
import logging

LOG=logging.getLogger('swmanager')

OVERLAYS={'siege_result','siege_attack_result'}
CLICK_INTERVAL=1.5
MAX_PAGE_CLICKS=3

def page(facts):return facts.get('overlay_page') or facts.get('overlay')

def handle(worker,image,now):
    navigation=getattr(worker.rec,'navigation',None)
    if not callable(getattr(navigation,'facts',None)):return False
    facts=navigation.facts(image,promotion_only=True)
    gate=worker.store.flag(worker.id,'siege_overlay_ack') or {}
    if facts.get('overlay') not in OVERLAYS:
        if gate:
            observation=worker.rec.recognize(image)
            known=observation.state not in {'unknown','loading','dungeon_promotion','waiting'}
            cycle=getattr(worker,'world_cycle',None)
            if not known and cycle and cycle.adapter:
                known=cycle.facts(image,time.monotonic()).get('verified') is True
            if known:
                worker.store.flag(worker.id,'siege_overlay_ack',{})
                if observation.state=='dungeon_home':
                    worker.history.append((time.time(),'siege_home_verified'))
                    LOG.info('%s siege_end home verified',worker.id)
        return False
    if (worker.cfg['mode']!='live' or worker.paused.is_set() or worker.emergency.is_set()
            or worker.stop.is_set() or worker.store.flag(worker.id,'manual_pause')):return True
    if worker.operation or worker.store.unresolved(worker.id):
        worker.pause('promotion_during_unresolved_operation');return True
    wall=time.time()
    same=gate.get('sent') and (gate.get('page') or gate.get('overlay'))==page(facts)
    if same:
        if wall-gate['at']>20:worker.pause('siege_overlay_unacknowledged');return True
        if wall-gate.get('last_at',gate['at'])<CLICK_INTERVAL:return True
        if gate.get('attempts',1)>=MAX_PAGE_CLICKS:return True
    fresh=worker.device.capture()
    current=navigation.facts(fresh,promotion_only=True)
    if (current.get('overlay')!=facts['overlay'] or page(current)!=page(facts)
            or current.get('close_verified') is not True):return True
    if (worker.paused.is_set() or worker.emergency.is_set() or worker.stop.is_set()
            or worker.store.flag(worker.id,'manual_pause') or worker.operation
            or worker.store.unresolved(worker.id)):return True
    point=current['close_xy'];worker.last_image=fresh
    worker.store.flag(worker.id,'siege_overlay_ack',{'sent':True,'at':gate['at'] if same else wall,
        'last_at':wall,'attempts':gate.get('attempts',1)+1 if same else 1,
        'overlay':facts['overlay'],'page':page(current)})
    try:worker.device.tap(tuple(round(v*fresh.size[i]/(1000,562)[i]) for i,v in enumerate(point)))
    except Exception as exc:
        from .windows_input import WindowsInputError
        if isinstance(exc,WindowsInputError) and str(exc) in {'windows_emergency_stop','windows_frame_expired','windows_fresh_capture_required'}:
            worker.store.flag(worker.id,'siege_overlay_ack',{})
        raise
    worker.history.append((time.time(),'dismiss_siege_result'))
    LOG.info('%s siege_end page=%s attempt=%s',worker.id,page(current),
             gate.get('attempts',1)+1 if same else 1)
    return True
