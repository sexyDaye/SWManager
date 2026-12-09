"""User 2026-11-13: per-account World Arena honor medal ledger (daily/monthly/
yearly/total), an Excel workbook, a manager page and a KakaoTalk button."""
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.dom import minidom
from swmanager.honor import HonorLedger


def iso(t):
    return t.astimezone(timezone.utc).isoformat()


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        db = sqlite3.connect(self.dir / 'world-arena.sqlite3')
        db.execute('CREATE TABLE rta_matches (id TEXT PRIMARY KEY, account TEXT NOT NULL, day TEXT NOT NULL, '
                   'result TEXT NOT NULL, before_wings INTEGER, after_wings INTEGER, source TEXT NOT NULL, ended TEXT NOT NULL)')
        db.commit(); db.close()
        self.h = HonorLedger(self.dir)
        self.t = datetime(2026, 11, 12, 10, 0, tzinfo=timezone(timedelta(hours=9)))

    def add(self, mid, account, minutes, result, medals, day='2026-11-12'):
        with self.h.connect() as db:
            db.execute('INSERT INTO rta_matches VALUES (?,?,?,?,1,0,?,?)',
                       (mid, account, day, result, 'verified_result', iso(self.t + timedelta(minutes=minutes))))
            db.execute('INSERT INTO honor_readings VALUES (?,?,?,1,0)', (mid, account, medals))

    def test_gains_are_measured_between_match_starts_and_estimated_at_the_end(self):
        self.add('a', 'account1', 0, 'victory', 1000)
        self.add('b', 'account1', 5, 'defeat', 1024)
        self.add('c', 'account1', 10, 'defeat', 1027)
        self.add('d', 'account1', 15, 'victory', 1027)            # last: estimated 24
        gains = {m['id']: (m['gain'], m['source']) for m in self.h.matches()}
        self.assertEqual(gains, {'a': (24, '실측'), 'b': (3, '실측'), 'c': (0, '실측'), 'd': (24, '추정')})
        s = self.h.report(now=datetime(2026, 11, 12, 12, 0))['summary']['account1']
        self.assertEqual((s['today'], s['total'], s['balance']), (51, 51, 1051))

    def test_misread_and_long_gaps_fall_back_to_the_result(self):
        self.add('a', 'account2', 0, 'victory', 2000)
        self.add('b', 'account2', 5, 'victory', 224)              # dropped digit: ignored
        self.add('c', 'account2', 10, 'defeat', 2048)
        self.add('d', 'account2', 300, 'victory', 2600)           # 5 h later: shop/other income between
        gains = {m['id']: m['gain'] for m in self.h.matches()}
        self.assertEqual(gains['a'], 24)                          # estimated (next reading unusable)
        self.assertEqual(gains['b'], 24)
        self.assertEqual(gains['c'], 0)                           # gap > 20 min: estimated loss

    def test_monthly_yearly_and_accounts_are_separate(self):
        self.add('a', 'account1', 0, 'victory', 10, day='2026-10-31')
        self.add('b', 'account3', 0, 'victory', 50, day='2026-11-12')
        r = self.h.report(now=datetime(2026, 11, 12, 12, 0))
        self.assertEqual([k for k, _ in r['monthly']], ['2026-11', '2026-10'])
        self.assertEqual(r['summary']['account1']['month'], 0)
        self.assertEqual(r['summary']['account1']['year'], 24)
        self.assertEqual(r['summary']['account3']['today'], 24)

    def test_excel_workbook_is_valid(self):
        self.add('a', 'account1', 0, 'victory', 1000)
        self.add('b', 'account1', 5, 'defeat', 1024)
        path = self.h.export_xlsx(self.dir / 'honor.xlsx')
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                minidom.parseString(z.read(name))
            self.assertIn('요약', z.read('xl/workbook.xml').decode('utf8'))
            self.assertEqual(sum(n.startswith('xl/worksheets/') for n in z.namelist()), 7)  # + 전투·자원 일별/월별

    def test_kakao_text(self):
        self.add('a', 'account1', 0, 'victory', 1000)
        text = self.h.text()
        self.assertIn('명예훈장', text); self.assertIn('[1번 계정]', text)
        self.assertIn('최근 7일', self.h.text('daily'))
        self.assertIn('1승0패 100%', self.h.text('daily'))
        self.assertIn('연별', self.h.text('yearly'))

    def test_daily_monthly_yearly_keep_wins_losses_and_rate(self):
        self.add('a', 'account1', 0, 'victory', 1000)
        self.add('b', 'account1', 5, 'defeat', 1024)
        self.add('c', 'account1', 10, 'defeat', 1024)
        r = self.h.report(now=datetime(2026, 11, 12, 12, 0))
        cell = dict(r['daily'])['2026-11-12']['account1']
        self.assertEqual((cell['matches'], cell['wins']), (3, 1))
        path = self.h.export_xlsx(self.dir / 'honor.xlsx')
        with zipfile.ZipFile(path) as z:
            daily = z.read('xl/worksheets/sheet2.xml').decode('utf8')
        for header in ('1번 계정 승', '1번 계정 패', '1번 계정 승률(%)', '합계 승률(%)'):
            self.assertIn(header, daily)
        self.assertIn('<v>33.3</v>', daily)


class OcrLookAlikes(unittest.TestCase):
    def test_korean_ocr_circle_is_zero_and_wings_are_ignored(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch
        from PIL import Image
        words = [{'words': [{'text': '5㉧49', 'x': 80, 'y': 88}]},
                 {'words': [{'text': '5㉧㉧1', 'x': 80, 'y': 348}]},
                 {'words': [{'text': '9/30', 'x': 80, 'y': 400}]}]
        out = SimpleNamespace(returncode=0, stdout=json.dumps(words).encode('utf-8'))
        with patch('subprocess.run', return_value=out):
            values = HonorLedger.ocr([Image.new('L', (420, 198))] * 2)
        self.assertEqual(values, [5049, 5001])


class KakaoButton(unittest.TestCase):
    def test_home_has_the_honor_button_and_it_answers(self):
        import test_remote_and_images as fixture
        f = fixture.RemoteTests(); f.setUp(); self.addCleanup(f.doCleanups)
        from swmanager.channel_menu import actions
        self.assertIn('통계', [a['messageText'] for a in actions(f.commands.handle('owner', '홈'))])
        reply = f.commands.handle('owner', '명예훈장 일별')
        self.assertIn('simpleText', reply['template']['outputs'][0])


if __name__ == '__main__':
    unittest.main()


class OpponentLeft(unittest.TestCase):
    """User 2026-11-13: wins by the opponent leaving (부전승) are counted."""
    def setUp(self):
        import shutil, json
        root = Path(__file__).resolve().parents[1] / 'qa-native/opponent-left-20261113'
        if not root.exists():
            self.skipTest('captured frames are required')
        self.dir = Path(tempfile.mkdtemp())
        for name in ('opponent-left', 'normal-victory'):
            folder = self.dir / 'world-arena-evidence' / name; folder.mkdir(parents=True)
            shutil.copy(root / f'{name}.jpg', folder / '0002.jpg')
            (folder / '0002.json').write_text(json.dumps({'stage': 'result'}), encoding='utf8')
        db = sqlite3.connect(self.dir / 'world-arena.sqlite3')
        db.execute('CREATE TABLE rta_matches (id TEXT PRIMARY KEY, account TEXT NOT NULL, day TEXT NOT NULL, '
                   'result TEXT NOT NULL, before_wings INTEGER, after_wings INTEGER, source TEXT NOT NULL, ended TEXT NOT NULL)')
        for i, name in enumerate(('opponent-left', 'normal-victory')):
            db.execute('INSERT INTO rta_matches VALUES (?,?,?,?,1,0,?,?)',
                       (name, 'account1', '2026-11-13', 'victory', 'verified_result', f'2026-11-13T00:0{i}:00+00:00'))
        db.commit(); db.close()
        self.h = HonorLedger(self.dir)

    def test_dialog_is_a_forfeit_and_normal_victory_is_not(self):
        self.assertEqual(self.h.opponent_left('opponent-left'), 1)
        self.assertEqual(self.h.opponent_left('normal-victory'), 0)
        self.h.sync_forfeits()
        r = self.h.report(now=datetime(2026, 11, 13, 12, 0))
        self.assertEqual(r['summary']['account1']['forfeits'], 1)
        self.assertIn('부전승 1', self.h.text())
