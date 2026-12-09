"""Read-only ledger audit after switching; never reset operations."""
import json
import sqlite3
from pathlib import Path

db=sqlite3.connect(Path('data-windows/ledger.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
for account in ('account1','account2'):
    flags=db.execute("SELECT name,value FROM account_flags WHERE account=? AND name IN ('dungeon','dungeon_change_pending')",(account,)).fetchall()
    pending=db.execute("SELECT count(*) FROM operations WHERE account=? AND status IN ('pending','uncertain')",(account,)).fetchone()[0]
    print(account,{k:json.loads(v) for k,v in flags},'unresolved',pending)
