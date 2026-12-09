"""Stream 옥절(account2) World Arena events: one line per finished match, plus errors/pauses."""
import os, sqlite3, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
db = sqlite3.connect(os.path.join(ROOT, 'data-runtime', 'world-arena.sqlite3'))
since = sys.argv[1] if len(sys.argv) > 1 else time.strftime('%Y-%m-%d %H:%M:%S')
seen = set()
log = open(os.path.join(ROOT, 'data-runtime', 'runtime.log'), encoding='utf-8', errors='replace'); log.seek(0, 2)
keys = ('ERROR', 'paused:', 'stall', 'stopped', 'roster', 'mismatch', 'input_fault', 'no_more_matches', 'wings')
while True:
    for mid, result, ended in db.execute("select id,result,ended from rta_matches where account='account2' and ended>=? order by ended", (since,)):
        if mid not in seen:
            seen.add(mid)
            n = db.execute("select count(*), sum(result='victory') from rta_matches where account='account2' and ended>=?", (since,)).fetchone()
            print(f'MATCH {n[0]} {result} at {str(ended)[11:19]} id={mid[:8]} (wins {n[1]}/{n[0]})', flush=True)
    for line in log.readlines():
        if 'account2' in line and any(k in line for k in keys):
            print('LOG', line.strip()[:220], flush=True)
    time.sleep(20)
