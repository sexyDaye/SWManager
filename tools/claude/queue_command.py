"""Queue one manager command the same way Claude did on 2026-11-26/27 (data-runtime/remote.sqlite3).

Usage:  .venv/Scripts/python.exe -X utf8 tools/claude/queue_command.py account2 world_arena
Actions used: world_arena (start WA until wings 0), resume, dungeon:death (normal management), pause.
The manager picks the command up within ~5 s; it expires after 5 minutes if not taken.
"""
import sqlite3
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
account, action = sys.argv[1], sys.argv[2]
db = sqlite3.connect(ROOT / 'data-runtime' / 'remote.sqlite3')
cid = uuid.uuid4().hex[:12]
db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)', (cid, 'local-claude', account, action, time.time() + 300, 'queued', ''))
db.commit()
time.sleep(20)
print(list(db.execute('select action,status,detail from commands where id=?', (cid,))))
