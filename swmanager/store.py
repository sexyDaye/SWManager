import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.scopes = {}   # design 36: {'account3': 'hunik'} -> flags under 'account3#hunik'
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS operations (
          id TEXT PRIMARY KEY, account TEXT, kind TEXT, cost INTEGER,
          period TEXT, status TEXT, created TEXT);
        CREATE TABLE IF NOT EXISTS events (
          id TEXT PRIMARY KEY, account TEXT, time TEXT, data TEXT,
          notification TEXT DEFAULT 'queued');
        CREATE TABLE IF NOT EXISTS account_flags (
          account TEXT, name TEXT, value TEXT, PRIMARY KEY(account,name));
        ''')
        if 'context' not in {row[1] for row in self.db.execute('PRAGMA table_info(operations)')}:
            self.db.execute('ALTER TABLE operations ADD COLUMN context TEXT')
        # Persistently interrupted inputs are uncertain, never retried.
        self.db.execute("UPDATE operations SET status='uncertain' WHERE status='pending'")

    def begin(self, account, kind, period, cost=0, max_count=None, max_cost=None):
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                if self.unresolved(account):
                    raise ValueError('Unresolved operation: manual reconciliation required')
                if kind == 'purchase':
                    n, used = self.usage(account, period)
                    if max_count is None or max_cost is None or n + 1 > max_count or used + cost > max_cost:
                        raise ValueError('Recharge limit missing or exceeded')
                oid = uuid.uuid4().hex
                self.db.execute('INSERT INTO operations(id,account,kind,cost,period,status,created) VALUES (?,?,?,?,?,?,?)',
                                (oid, account, kind, cost, period, 'pending', timestamp()))
                self.db.execute('COMMIT')
                return oid
            except Exception:
                self.db.execute('ROLLBACK')
                raise

    def purchase_context(self, oid, baseline=None):
        with self.lock:
            if baseline is not None:
                self.db.execute('UPDATE operations SET context=? WHERE id=? AND kind=\'purchase\'',
                                (json.dumps(baseline), oid))
            row = self.db.execute('SELECT context FROM operations WHERE id=? AND kind=\'purchase\'', (oid,)).fetchone()
            return json.loads(row[0]) if row and row[0] else None

    def purchase_screenshots(self, account, oid):
        with self.lock:
            rows = self.db.execute('SELECT data FROM events WHERE account=? ORDER BY time DESC', (account,)).fetchall()
            return [data['screenshot'] for row in rows
                    if (data := json.loads(row[0])).get('operation_id') == oid and data.get('screenshot')]

    def usage(self, account, period):
        with self.lock:
            return self.db.execute("""SELECT COUNT(*), COALESCE(SUM(cost),0) FROM operations
                WHERE account=? AND kind='purchase' AND status!='cancelled'
                AND (period=? OR status IN ('pending','uncertain'))""", (account, period)).fetchone()

    def unresolved(self, account):
        with self.lock:
            return self.db.execute("SELECT id,kind,status FROM operations WHERE account=? AND status IN ('pending','uncertain')",
                                   (account,)).fetchall()

    def finish(self, oid, status):
        if status not in {'confirmed', 'uncertain', 'cancelled', 'unverified'}:
            raise ValueError('Invalid reconciliation status')
        with self.lock:
            if status == 'unverified' and self.db.execute('SELECT kind FROM operations WHERE id=?', (oid,)).fetchone() != ('sale',):
                raise ValueError('Only a sale can be retained as unverified')
            self.db.execute('UPDATE operations SET status=? WHERE id=?', (status, oid))

    def reconcile(self, oid, status):
        with self.lock:
            if not self.db.execute("SELECT id FROM operations WHERE id=? AND status IN ('pending','uncertain')", (oid,)).fetchone():
                raise ValueError('Unknown or already resolved operation')
            self.finish(oid, status)

    def event(self, account, data):
        with self.lock:
            eid = uuid.uuid4().hex
            self.db.execute('INSERT INTO events(id,account,time,data) VALUES (?,?,?,?)',
                            (eid, account, timestamp(), json.dumps(data, ensure_ascii=False)))
            return eid

    def notify_status(self, eid, status):
        with self.lock:
            self.db.execute('UPDATE events SET notification=? WHERE id=?', (status, eid))

    def queued_events(self):
        with self.lock:
            return self.db.execute("SELECT id,account,time,data FROM events WHERE notification='queued'").fetchall()

    def flag(self, account, name, value=None):
        if self.scopes:
            from .game_identity import scoped
            account = scoped(account, name, self.scopes)
        with self.lock:
            if value is not None:
                self.db.execute('INSERT OR REPLACE INTO account_flags VALUES(?,?,?)',
                                (account,name,json.dumps(value)))
            row=self.db.execute('SELECT value FROM account_flags WHERE account=? AND name=?',(account,name)).fetchone()
            return json.loads(row[0]) if row else None
