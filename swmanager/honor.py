"""World Arena honor medal ledger (명예훈장 장부), per account.

User 2026-11-13: keep each account's honor medals like a spreadsheet — daily
gain, total so far, monthly and yearly gain — visible in the manager and from
a KakaoTalk button.

Source of truth: the medal counter on the World Arena lobby (bottom left). The
first evidence frame of every match (``0001.jpg``, stage ``lobby``) shows the
balance just before the match. A match's gain is the next match's starting
balance minus its own (same account, within 20 minutes, 0..60). The last match
of a session is also read from its own result reward. Displayed rewards take
priority over balance deltas. Unread defeats remain pending, never confirmed
as zero; wins may use a clearly marked historical estimate.
"""
import json
import logging
import os
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

LOG = logging.getLogger('swmanager')
MAX_GAP = timedelta(minutes=20)
MAX_MATCH_GAIN = 60
DEFAULT_WIN_GAIN = 24
BATCH = 20
NAMES = {'account1': '1번', 'account2': '2번', 'account3': '3번'}


def number(value):
    return f'{value:,}' if isinstance(value, int) else '-'


def rate(cell):
    return round(100 * cell['wins'] / cell['matches'], 1) if cell.get('matches') else 0.0


def record(cell, compact=False):
    """'13승 9패 59%' (User 2026-11-13: daily/monthly/yearly win-loss and rate)."""
    if not cell.get('matches'):
        return '-'
    wins, losses = cell['wins'], cell['matches'] - cell['wins']
    return (f"{wins}승{losses}패 {rate(cell):.0f}%" if compact else f"{wins}승 {losses}패 ({rate(cell):.0f}%)")


def combined(cells):
    return {'gain': sum(c['gain'] for c in cells.values()), 'matches': sum(c['matches'] for c in cells.values()),
            'wins': sum(c['wins'] for c in cells.values()), 'forfeits': sum(c.get('forfeits', 0) for c in cells.values()),
            'loss_gain':sum(c.get('loss_gain',0) for c in cells.values()),'pending':sum(c.get('pending',0) for c in cells.values())}


def reward_note(loss_gain,pending=0):
    parts=[]
    if loss_gain:parts.append(f'패배 보상 +{number(loss_gain)} 포함')
    if pending:parts.append(f'보상 확인 대기 {number(pending)}경기')
    return ' · '.join(parts)


def forfeit_note(cell, compact=False):
    n = cell.get('forfeits', 0)
    return '' if not n else (f' (부{n})' if compact else f' · 부전승 {n}')


class HonorLedger:
    def __init__(self, data_dir):
        self.data = Path(data_dir)
        self.db_path = self.data / 'world-arena.sqlite3'
        self.evidence = self.data / 'world-arena-evidence'
        self.xlsx_path = self.data / '통계_기록.xlsx'   # 2026-11-13: '명예훈장' menu renamed '통계'
        self.lock = threading.Lock()
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS honor_readings (match_id TEXT PRIMARY KEY, account TEXT, '
                       'medals INTEGER, attempts INTEGER NOT NULL DEFAULT 0, read_at REAL)')
            # 2026-11-13 user: count wins by the opponent leaving (부전승).
            # 1 = '상대방이 나갔습니다' dialog, 0 = normal result, -1 = no result frame.
            db.execute('CREATE TABLE IF NOT EXISTS honor_forfeits (match_id TEXT PRIMARY KEY, forfeit INTEGER, checked_at REAL)')
            db.execute('CREATE TABLE IF NOT EXISTS honor_rewards (match_id TEXT PRIMARY KEY, account TEXT, '
                       'medals INTEGER, attempts INTEGER NOT NULL DEFAULT 0, read_at REAL, frame TEXT, fingerprint TEXT)')
        self.left_template = None

    def connect(self):
        return sqlite3.connect(self.db_path, timeout=15)

    # ------------------------------------------------------------------ reading
    @staticmethod
    def crop(path):
        from PIL import Image
        return HonorLedger.crop_image(Image.open(path))

    @staticmethod
    def crop_image(im):
        from PIL import Image, ImageOps
        im = im.convert('RGB')
        w, h = im.size
        box = (int(112 / 1920 * w), int(922 / 1080 * h), int(252 / 1920 * w), int(988 / 1080 * h))
        return ImageOps.grayscale(im.crop(box)).resize((420, 198), Image.Resampling.LANCZOS)

    @staticmethod
    def ocr(crops):
        """One Windows OCR call for up to BATCH crops stacked vertically."""
        from PIL import Image
        script = Path(__file__).with_name('windows_ocr.ps1').read_text(encoding='utf-8')
        row = 260
        atlas = Image.new('L', (600, row * len(crops)), 0)
        for i, crop in enumerate(crops):
            atlas.paste(crop, (30, i * row + 20))
        with tempfile.TemporaryDirectory(prefix='honor-') as directory:
            path = os.path.abspath(os.path.join(directory, 'atlas.png'))
            atlas.save(path)
            command = script.replace('param([Parameter(Mandatory=$true)][string]$ImagePath)',
                                     "$ImagePath='" + path.replace("'", "''") + "'", 1)
            result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                                    capture_output=True, timeout=90,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            return [None] * len(crops)
        lines = json.loads(result.stdout.decode('utf-8-sig') or '[]')
        lines = [lines] if isinstance(lines, dict) else lines
        values = [None] * len(crops)
        for line in lines:
            words = line.get('words') or []
            raw = ''.join(word['text'] for word in words)
            if not words or '/' in raw:      # '9/30' is the wing counter below
                continue
            # 2026-11-13: the Korean OCR reads this font's round 0 as '㉧'
            # (5049 -> '5㉧49' -> 549). Map look-alikes before keeping digits.
            raw = raw.translate(str.maketrans({c: '0' for c in 'OoDQ㉧ㅇ○◯〇Ｏ０@'} | {c: '1' for c in 'Il|'}))
            digits = re.sub(r'[^0-9]', '', raw)
            index = int(words[0]['y'] // row)
            if digits and index < len(values) and 1 <= len(digits) <= 6:
                values[index] = int(digits)
        return values

    def opponent_left(self, match_id):
        """1 when a result frame shows '상대방이 나갔습니다. 전투에서 승리하였습니다.'"""
        import numpy as np, cv2
        from PIL import Image
        if self.left_template is None:
            path = Path(__file__).resolve().parents[1] / 'profiles/templates/world_arena/opponent_left.png'
            self.left_template = np.asarray(Image.open(path).convert('L'), dtype=np.uint8)
        folder = self.evidence / match_id
        found = None
        for meta in sorted(folder.glob('*.json')):
            try:
                if json.loads(meta.read_text(encoding='utf8')).get('stage') != 'result':
                    continue
            except (OSError, ValueError):
                continue
            frame = meta.with_suffix('.jpg')
            if not frame.exists():
                continue
            im = np.asarray(Image.open(frame).convert('L').resize((1920, 1080)), dtype=np.uint8)[320:520, 640:1280]
            score = float(cv2.matchTemplate(im, self.left_template, cv2.TM_CCOEFF_NORMED).max())
            found = 1 if score >= .8 or found == 1 else 0     # measured: 1.00 vs <= .19
        return found

    def sync_forfeits(self):
        with self.connect() as db:
            rows = db.execute('SELECT m.id, m.ended, m.result FROM rta_matches m LEFT JOIN honor_forfeits f ON f.match_id=m.id '
                              'WHERE f.match_id IS NULL').fetchall()
        done = 0
        for match_id, ended, result in rows:
            value = 0 if result != 'victory' else self.opponent_left(match_id)
            if value is None:
                at = datetime.fromisoformat(ended)
                at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - at < timedelta(minutes=30):
                    continue                     # result frame may still be written
                value = -1
            with self.connect() as db:
                db.execute('INSERT OR REPLACE INTO honor_forfeits VALUES (?,?,?)', (match_id, value, time.time()))
            done += 1
        return done

    def sync(self, limit=None):
        """Read the starting balance of every recorded match not read yet."""
        if os.name != 'nt' or not self.lock.acquire(blocking=False):
            return 0
        try:
            with self.connect() as db:
                rows = db.execute(
                    'SELECT m.id, m.account FROM rta_matches m LEFT JOIN honor_readings h ON h.match_id=m.id '
                    'WHERE h.match_id IS NULL OR (h.medals IS NULL AND h.attempts<2) ORDER BY m.ended').fetchall()
            todo = []
            for match_id, account in rows:
                folder = self.evidence / match_id
                frame, meta = folder / '0001.jpg', folder / '0001.json'
                stage = None
                try:
                    stage = json.loads(meta.read_text(encoding='utf8')).get('stage')
                except (OSError, ValueError):
                    pass
                if stage != 'lobby' or not frame.exists():
                    with self.connect() as db:
                        db.execute('INSERT OR REPLACE INTO honor_readings VALUES (?,?,NULL,2,?)',
                                   (match_id, account, time.time()))
                    continue
                todo.append((match_id, account, frame))
            if limit:
                todo = todo[:limit]
            done = 0
            for start in range(0, len(todo), BATCH):
                chunk = todo[start:start + BATCH]
                try:
                    values = self.ocr([self.crop(frame) for _, _, frame in chunk])
                except Exception:
                    LOG.exception('honor medal OCR failed')
                    values = [None] * len(chunk)
                with self.connect() as db:
                    for (match_id, account, _), value in zip(chunk, values):
                        old = db.execute('SELECT attempts FROM honor_readings WHERE match_id=?', (match_id,)).fetchone()
                        db.execute('INSERT OR REPLACE INTO honor_readings VALUES (?,?,?,?,?)',
                                   (match_id, account, value, (old[0] if old else 0) + 1, time.time()))
                done += len(chunk)
            rewards = self.sync_rewards(limit)
            forfeits = self.sync_forfeits()
            if done or forfeits or rewards:
                LOG.info('honor medals: read %d match lobby frames, %d result rewards, %d results checked for opponent left', done, rewards, forfeits)
            return done + forfeits + rewards
        finally:
            self.lock.release()

    def sync_rewards(self,limit=None):
        from .honor_rewards import result_evidence,verified_zero
        with self.connect() as db:
            rows=db.execute('SELECT m.id,m.account,m.result,r.medals,r.attempts,r.fingerprint FROM rta_matches m '
                'LEFT JOIN honor_rewards r ON r.match_id=m.id AND r.account=m.account ORDER BY m.ended').fetchall()
        todo=[];missing=[]
        for mid,account,result,medals,attempts,old_fingerprint in rows:
            known=old_fingerprint if medals is not None or (attempts or 0)>=2 else None
            frame,fingerprint,crops=result_evidence(self.evidence/mid,account,result,known)
            if old_fingerprint==fingerprint and (medals is not None or (attempts or 0)>=2):continue
            attempts=(attempts or 0) if old_fingerprint==fingerprint else 0
            if crops is None:
                if medals is not None:continue  # archived evidence cannot erase a verified reward
                missing.append((mid,account,None,2,time.time(),frame,fingerprint));continue
            todo.append((mid,account,attempts,frame,fingerprint,crops,medals))
            if limit and len(todo)>=limit:break
        with self.connect() as db:
            db.executemany('INSERT OR REPLACE INTO honor_rewards VALUES (?,?,?,?,?,?,?)',missing)
        done=0
        for start in range(0,len(todo),max(1,BATCH//2)):
            chunk=todo[start:start+max(1,BATCH//2)]
            try:values=self.ocr([crop for row in chunk for crop in row[5]])
            except Exception:
                LOG.exception('honor result reward OCR failed');values=[None]*(len(chunk)*2)
            with self.connect() as db:
                for i,(mid,account,attempts,frame,fingerprint,crops,previous) in enumerate(chunk):
                    pair=values[i*2:i*2+2]
                    value=pair[0] if (len(pair)==2 and type(pair[0]) is int and pair[0]==pair[1]
                        and 0<=pair[0]<=MAX_MATCH_GAIN) else None
                    if (value is None and len(pair)==2 and any(type(v) is int and v==0 for v in pair)
                            and all(v is None or (type(v) is int and v==0) for v in pair)
                            and verified_zero(crops[1])):value=0
                    if value is None and previous is not None:continue
                    db.execute('INSERT OR REPLACE INTO honor_rewards VALUES (?,?,?,?,?,?,?)',
                        (mid,account,value,attempts+1,time.time(),frame,fingerprint))
                    done+=1
        return done

    # ------------------------------------------------------------- calculation
    def matches(self):
        with self.connect() as db:
            rows = db.execute('SELECT m.id, m.account, m.day, m.ended, m.result, h.medals, f.forfeit, r.medals FROM rta_matches m '
                              'LEFT JOIN honor_readings h ON h.match_id=m.id LEFT JOIN honor_forfeits f ON f.match_id=m.id '
                              'LEFT JOIN honor_rewards r ON r.match_id=m.id AND r.account=m.account '
                              'ORDER BY m.account, m.ended').fetchall()
        by = defaultdict(list)
        for match_id, account, day, ended, result, medals, forfeit, reward in rows:
            at = datetime.fromisoformat(ended)
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            by[account].append({'id': match_id, 'account': account, 'day': day, 'ended': ended,
                                'at': at, 'win': result == 'victory', 'balance': medals,
                                'forfeit': forfeit == 1 and result == 'victory','reward':reward})
        out = []
        for account, items in by.items():
            # Drop isolated misreads (a dropped digit): a balance far from both
            # neighbours is not a balance.
            for i, m in enumerate(items):
                near = [x['balance'] for x in items[max(0, i - 2):i + 3] if x is not m and x['balance'] is not None]
                if m['balance'] is not None and near and min(abs(m['balance'] - v) for v in near) > 200:
                    m['balance'] = None
            exact = []
            for i, m in enumerate(items):
                nxt = items[i + 1] if i + 1 < len(items) else None
                m['gain'] = None
                if type(m['reward']) is int and 0<=m['reward']<=MAX_MATCH_GAIN:
                    m.update(gain=m['reward'],source='실측',method='결과 화면')
                elif (nxt and m['balance'] is not None and nxt['balance'] is not None
                        and nxt['at'] - m['at'] <= MAX_GAP and 0 <= nxt['balance'] - m['balance'] <= MAX_MATCH_GAIN):
                    m['gain'] = nxt['balance'] - m['balance']
                    m['source'] = '실측'
                    m['method'] = '보유량 차이'
                if m['gain'] is not None and m['win']:exact.append(m['gain'])
            usual = Counter(exact[-30:]).most_common(1)[0][0] if exact else DEFAULT_WIN_GAIN
            for m in items:
                if m['gain'] is None:
                    m['gain'] = usual if m['win'] else 0
                    m['source'] = '추정' if m['win'] else '확인 대기'
                    m['method'] = '승리 보상 추정' if m['win'] else '패배 보상 판독 대기'
            out.extend(items)
        return out

    def report(self, now=None):
        now = now or datetime.now()
        today, month, year = now.strftime('%Y-%m-%d'), now.strftime('%Y-%m'), now.strftime('%Y')
        items = self.matches()
        accounts = sorted({m['account'] for m in items})
        daily = defaultdict(lambda: defaultdict(lambda: {'gain': 0, 'matches': 0, 'wins': 0, 'estimated': 0, 'forfeits': 0,
                                                         'loss_gain':0,'pending':0}))
        for m in items:
            for key in (m['day'], m['day'][:7], m['day'][:4], 'total'):
                cell = daily[key][m['account']]
                cell['gain'] += m['gain']; cell['matches'] += 1; cell['wins'] += m['win']
                cell['forfeits'] += m['forfeit']
                cell['estimated'] += m['source'] == '추정'
                cell['pending'] += m['source'] == '확인 대기'
                if not m['win']:cell['loss_gain'] += m['gain']
        summary = {}
        for account in accounts:
            balances = [m for m in items if m['account'] == account and m['balance'] is not None]
            last = balances[-1] if balances else None
            balance = None
            balance_pending=0
            if last:
                # The last reading is the balance before that match; add the
                # (measured or estimated) gain of the matches after it.
                later = [m for m in items if m['account'] == account and m['at'] >= last['at']]
                balance_pending=sum(m['source']=='확인 대기' for m in later)
                if not balance_pending:balance = last['balance'] + sum(m['gain'] for m in later)
            summary[account] = {
                'balance': balance,
                'today': daily[today][account]['gain'], 'month': daily[month][account]['gain'],
                'year': daily[year][account]['gain'], 'total': daily['total'][account]['gain'],
                'matches': daily['total'][account]['matches'], 'wins': daily['total'][account]['wins'],
                'today_matches': daily[today][account]['matches'], 'today_wins': daily[today][account]['wins'],
                'today_forfeits': daily[today][account]['forfeits'], 'forfeits': daily['total'][account]['forfeits'],
                'today_loss_gain':daily[today][account]['loss_gain'],'loss_gain':daily['total'][account]['loss_gain'],
                'today_pending':daily[today][account]['pending'],'pending':daily['total'][account]['pending'],
                'balance_pending':balance_pending,
                'since': min((m['day'] for m in items if m['account'] == account), default=None)}
        def table(length):
            keys = sorted({k for k in daily if k != 'total' and len(k) == length}, reverse=True)
            return [(k, {a: dict(daily[k][a]) for a in accounts}) for k in keys]
        return {'accounts': accounts, 'summary': summary, 'daily': table(10), 'monthly': table(7),
                'yearly': table(4), 'matches': items, 'generated': now}

    # ------------------------------------------------------------------ outputs
    def text(self, kind='summary'):
        r = self.report()
        now = r['generated']
        if kind == 'summary':
            lines = [f"명예훈장 · {now:%m.%d %H:%M}"]
            for a in r['accounts']:
                s = r['summary'][a]
                lines += ['', f"[{NAMES.get(a, a)} 계정] 보유 {number(s['balance'])}개",
                          f"오늘 +{number(s['today'])} · " + record({'wins': s['today_wins'], 'matches': s['today_matches']})
                          + forfeit_note({'forfeits': s['today_forfeits']}),
                          f"이번 달 +{number(s['month'])} · 올해 +{number(s['year'])}",
                          f"누적 +{number(s['total'])} · " + record({'wins': s['wins'], 'matches': s['matches']})
                          + forfeit_note({'forfeits': s['forfeits']})]
                note=reward_note(s['today_loss_gain'],s['today_pending'])
                if note:lines.append('오늘 '+note)
            total = sum(r['summary'][a]['today'] for a in r['accounts'])
            lines += ['', f"3계정 오늘 합계 +{number(total)}"]
            return '\n'.join(lines)
        rows = {'daily': r['daily'][:7], 'monthly': r['monthly'][:6], 'yearly': r['yearly'][:5]}[kind]
        title = {'daily': '최근 7일', 'monthly': '월별', 'yearly': '연별'}[kind]
        lines = [f'명예훈장 · 전적 {title}']
        for key, cells in rows:
            label = key[5:].replace('-', '.') if kind == 'daily' else key.replace('-', '.')
            total = combined(cells)
            lines += ['', f"{label}  계 +{number(total['gain'])} · {record(total, True)}{forfeit_note(total, True)}"]
            lines += [f" {NAMES.get(a, a)} +{number(c['gain'])} · {record(c, True)}{forfeit_note(c, True)}"
                      + (' · '+reward_note(c.get('loss_gain',0),c.get('pending',0)) if c.get('loss_gain') or c.get('pending') else '')
                      for a, c in cells.items() if c['matches']]
        return '\n'.join(lines)

    def export_xlsx(self, path=None):
        r = self.report()
        path = Path(path or self.xlsx_path)
        accounts = r['accounts']
        heads = [NAMES.get(a, a) + ' 계정' for a in accounts]
        summary = [['계정', '현재 보유', '오늘 획득', '이번 달', '올해', '누적 획득', '누적 경기', '승', '승률(%)', '부전승', '판당 평균', '기록 시작일',
                    '오늘 패배 보상(합계 포함)','누적 패배 보상(합계 포함)','보상 확인 대기 경기']]
        for a in accounts:
            s = r['summary'][a]
            summary.append([NAMES.get(a, a) + ' 계정', s['balance'], s['today'], s['month'], s['year'], s['total'],
                            s['matches'], s['wins'], round(100 * s['wins'] / s['matches'], 1) if s['matches'] else 0, s['forfeits'],
                             round(s['total'] / s['matches'], 1) if s['matches'] else 0, s['since'],
                             s['today_loss_gain'],s['loss_gain'],s['pending']])
        def wide(rows, label):
            # Per account: medals, matches, wins, losses, win rate; then totals.
            fields = ['획득', '경기', '승', '패', '승률(%)', '부전승','패배 보상(합계 포함)','보상 확인 대기']
            out = [[label] + [h + ' ' + f for h in heads + ['합계'] for f in fields]]
            for key, cells in rows:
                line = [key]
                for c in [cells[a] for a in accounts] + [combined(cells)]:
                    line += ([c['gain'], c['matches'], c['wins'], c['matches'] - c['wins'], rate(c), c.get('forfeits', 0),
                              c.get('loss_gain',0),c.get('pending',0)] if c['matches'] else [None] * len(fields))
                out.append(line)
            return out
        detail = [['일시(KST)', '날짜', '계정', '결과', '시작 시 보유', '획득', '확인 방식', '비고','산출 근거']]
        for m in sorted(r['matches'], key=lambda m: m['at'], reverse=True):
            local = m['at'].astimezone()
            detail.append([local.strftime('%Y-%m-%d %H:%M'), m['day'], NAMES.get(m['account'], m['account']) + ' 계정',
                            '승' if m['win'] else '패', m['balance'], m['gain'] if m['source']!='확인 대기' else None,
                            m['source'], '부전승' if m['forfeit'] else None,m['method']])
        width = [9] * (8 * (len(accounts) + 1))
        sheets = [('요약', summary, [12, 11, 11, 11, 11, 11, 10, 8, 9, 8, 10, 12,24,24,20]),
                  ('일별', wide(r['daily'], '날짜'), [12] + width),
                  ('월별', wide(r['monthly'], '월'), [10] + width),
                  ('연별', wide(r['yearly'], '연도'), [8] + width),
                  ('경기별', detail, [17, 12, 10, 6, 12, 7, 10, 9,22])]
        try:   # 2026-11-13: Arena / Dimension Arena results and energy per account
            from .battle_log import shared, BattleLog
            log = shared(self.data)
            widths = [12, 10] + [10] * 11
            sheets += [('전투·자원 일별', [BattleLog.HEADER] + log.rows(10), widths),
                       ('전투·자원 월별', [BattleLog.HEADER] + log.rows(7), widths)]
        except Exception:
            LOG.exception('battle log sheet failed')
        write_xlsx(path, sheets)
        return path


# ---------------------------------------------------------------- tiny xlsx
def _column(index):
    name = ''
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _sheet_xml(rows, widths):
    cols = ''.join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths))
    body = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row):
            ref = f'{_column(c)}{r}'
            style = ' s="1"' if r == 1 else ' s="2"' if isinstance(value, int) and not isinstance(value, bool) else ''
            if value is None:
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(f'<c r="{ref}"{style}><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"{style}><is><t>{escape(str(value))}</t></is></c>')
        body.append(f'<row r="{r}">{"".join(cells)}</row>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            f'</sheetView></sheetViews><cols>{cols}</cols><sheetData>{"".join(body)}</sheetData></worksheet>')


def write_xlsx(path, sheets):
    """Minimal .xlsx (no external package): bold shaded header, #,##0 numbers."""
    path = Path(path)
    tmp = path.with_suffix('.tmp.xlsx')
    names = [name for name, _, _ in sheets]
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml',
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + ''.join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(len(sheets))) + '</Types>')
        z.writestr('_rels/.rels',
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '</Relationships>')
        z.writestr('xl/workbook.xml',
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + ''.join(f'<sheet name="{escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names))
                   + '</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + ''.join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                             for i in range(len(sheets)))
                   + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   '</Relationships>')
        z.writestr('xl/styles.xml',
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="맑은 고딕"/></font>'
                   '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="맑은 고딕"/></font></fonts>'
                   '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
                   '<fill><patternFill patternType="solid"><fgColor rgb="FF2F5597"/></patternFill></fill></fills>'
                   '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="3"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/>'
                   '<xf numFmtId="3" applyNumberFormat="1"/></cellXfs></styleSheet>')
        for i, (_, rows, widths) in enumerate(sheets):
            z.writestr(f'xl/worksheets/sheet{i + 1}.xml', _sheet_xml(rows, widths))
    os.replace(tmp, path)
