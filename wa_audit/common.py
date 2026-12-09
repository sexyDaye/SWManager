"""Shared paths, names and runtime.log access for wa_audit (design 31). Read-only on every source."""
import json
import os
import re
import time
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'data-runtime'
LOG = RUNTIME / 'runtime.log'
MATCHLOG = RUNTIME / 'wa-matchlog'
DRAFT = RUNTIME / 'draft-reasons'
EVIDENCE = RUNTIME / 'world-arena-evidence'
OUT = Path(__file__).resolve().parent / 'logs'
OKJEOL = 'account2'
ACCOUNT_KO = {'account1': '다에', 'account2': '옥절', 'account3': '희옥'}

LINE = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),(\d{3}) (\w+) (.*)$')


def parse_line(line):
    """(epoch, level, account or None, message) or None."""
    m = LINE.match(line.rstrip('\r\n'))
    if not m:
        return None
    try:
        ts = time.mktime(time.strptime(m.group(1), '%Y-%m-%d %H:%M:%S')) + int(m.group(2)) / 1000
    except ValueError:
        return None
    rest = m.group(4)
    account = None
    head = rest.split(' ', 1)
    if head[0].startswith('account') and head[0][7:].isdigit():
        account = head[0]
        rest = head[1] if len(head) > 1 else ''
    return ts, m.group(3), account, rest


def stamp(ts):
    return time.strftime('%H:%M:%S', time.localtime(ts)) if ts else '-'


def day(ts):
    return time.strftime('%Y-%m-%d', time.localtime(ts))


def _ts_at(fh, offset):
    """Timestamp of the first full line at or after a byte offset (None at EOF)."""
    fh.seek(offset)
    if offset:
        fh.readline()
    for _ in range(50):
        raw = fh.readline()
        if not raw:
            return None
        p = parse_line(raw.decode('utf-8', 'replace'))
        if p:
            return p[0]
    return None


def seek_time(fh, since, size):
    """Byte offset of the first line at/after `since` (runtime.log is written in time order)."""
    lo, hi = 0, size
    while hi - lo > 65536:
        mid = (lo + hi) // 2
        t = _ts_at(fh, mid)
        if t is None or t >= since:
            hi = mid
        else:
            lo = mid
    return lo


def read_log(since=None, until=None, offset=None, account=None):
    """Yield (offset_after, epoch, level, account, message) for runtime.log lines in a window.
    Continuation lines (tracebacks) are attached to the previous entry's message."""
    if not LOG.exists():
        return
    size = LOG.stat().st_size
    with open(LOG, 'rb') as fh:
        start = offset if offset is not None else (seek_time(fh, since, size) if since else 0)
        if start > size:
            start = 0
        fh.seek(start)
        if start and offset is None:
            fh.readline()
        pending = None
        while True:
            raw = fh.readline()
            if not raw:
                break
            if not raw.endswith(b'\n'):          # a line still being written: stop before it
                fh.seek(-len(raw), os.SEEK_CUR)
                break
            text = raw.decode('utf-8', 'replace')
            p = parse_line(text)
            if p is None:
                if pending:
                    pending = (pending[0], pending[1], pending[2], pending[3] + '\n' + text.rstrip())
                continue
            if pending:
                yield (fh.tell() - len(raw),) + pending
            pending = p
            if until and p[0] > until:
                pending = None
                break
        if pending:
            yield (fh.tell(),) + pending


@lru_cache(maxsize=1)
def _names():
    out = {}
    for name in ('skill-kb-ko.json', 'skill-kb.json'):
        try:
            data = json.loads((ROOT / 'data-reference' / name).read_text(encoding='utf8'))['monsters']
        except Exception:
            continue
        for cid, m in data.items():
            if cid not in out or not out[cid]:
                out[cid] = m.get('name_ko') or ''
            out.setdefault(cid + '_en', m.get('name') or '')
    return out


def name(cid):
    if cid is None:
        return '미식별'
    n = _names()
    c = str(cid)
    return n.get(c) or n.get(c + '_en') or c


def load_jsonl(path):
    rows = []
    try:
        with open(path, encoding='utf8') as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass
    except FileNotFoundError:
        pass
    return rows


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding='utf8')
    tmp.replace(path)


def append_jsonl(path, rows):
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf8') as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, default=str) + '\n')
