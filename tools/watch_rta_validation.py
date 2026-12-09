"""Read-only match/account progress watcher. Never dispatches game input."""
import json,sqlite3,time
from pathlib import Path
from datetime import datetime

db=sqlite3.connect('file:data-windows/ledger.sqlite3?mode=ro',uri=True)
log=Path('data-windows/runtime.log');offset=log.stat().st_size
last=None;last_print=0
end=time.monotonic()+14400
while time.monotonic()<end:
    row=db.execute('SELECT value FROM account_flags WHERE account=? AND name=?',('account1','world_arena_task')).fetchone()
    t=json.loads(row[0]) if row else {};summary=t.get('summary',{})
    state={k:t.get(k) for k in ('enabled','phase','remaining','input_fault')}
    state['summary']=summary
    with log.open(encoding='utf-8') as f:
        f.seek(offset);lines=f.readlines();offset=f.tell()
    important=[line.strip().split(' evidence=')[0] for line in lines
               if 'account1 world_arena' in line or ('account3' in line and ('paused:' in line or 'action=' in line))]
    if state!=last or time.monotonic()-last_print>=25:
        print(datetime.now().strftime('%H:%M:%S'),json.dumps(state,ensure_ascii=False),flush=True)
        if important:print('\n'.join(important[-5:]),flush=True)
        last=state;last_print=time.monotonic()
    if summary.get('played',0)>=30:break
    time.sleep(2)
