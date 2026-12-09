"""2026-11-20 14:36 account3: the worker thread stopped observing right after a
challenge-entry request (no pause, no error, no log for minutes) and only a
restart recovered it. Python cannot show where a live thread is blocked, so
this watchdog writes every thread's stack to a file when an unpaused worker
has not completed an observation for STALE_SECONDS. Diagnostics only: it never
touches input, state or the game.
"""
import faulthandler,logging,threading,time
from pathlib import Path

LOG=logging.getLogger('swmanager')
STALE_SECONDS=120
CHECK_SECONDS=15
REPEAT_SECONDS=600

def stale(w,now):
    if w.paused.is_set() or w.stop.is_set() or w.emergency.is_set():return False
    if w.store.flag(w.id,'manual_pause'):return False
    challenge=getattr(w,'challenge',None)
    if challenge and challenge.thread and challenge.thread.is_alive():return False
    if getattr(w,'boot_preparing',False):return False
    seen=w.last_seen
    return seen is not None and now-seen>STALE_SECONDS

def dump(folder,w,now):
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/f"{time.strftime('%Y%m%d-%H%M%S',time.localtime(now))}-{w.id}.txt"
    with path.open('w',encoding='utf8') as out:
        out.write(f'{w.id} last_seen {now-w.last_seen:.0f}s ago state={getattr(w,"state",None)}\n\n');out.flush()
        faulthandler.dump_traceback(file=out,all_threads=True)
    return path

def start(manager):
    folder=Path(manager.cfg['data_dir'])/'hang-dumps';last={}
    def loop():
        while True:
            time.sleep(CHECK_SECONDS)
            now=time.time()
            for w in manager.workers:
                try:
                    if stale(w,now) and now-last.get(w.id,0)>REPEAT_SECONDS:
                        last[w.id]=now;path=dump(folder,w,now)
                        LOG.warning('%s worker idle %.0fs without observation -> thread stacks %s',w.id,now-w.last_seen,path)
                except Exception:
                    LOG.exception('hang watch failed for %s',getattr(w,'id','?'))
    threading.Thread(target=loop,daemon=True,name='hang-watch').start()
