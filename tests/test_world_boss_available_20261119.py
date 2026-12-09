"""2026-11-19 user: during World Boss settlement show when it becomes possible (all accounts)."""
import time
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from PIL import Image

import test_safety as safety
from swmanager import world_boss as wb
from swmanager.vision import Observation
from swmanager.world_boss_controls import menu, start_worker
from swmanager.channel_menu import actions
from swmanager.reports import readable_summary

ROOT = Path(__file__).resolve().parents[1]
ACCOUNTS = ('account1', 'account2', 'account3')


class Parse(unittest.TestCase):
    def test_remaining_time_text(self):
        self.assertEqual(wb.remaining_seconds('(남은시간 00:56:43)'), 3403)
        self.assertEqual(wb.remaining_seconds('남은시간 1:02:03'), 3723)
        for bad in ('01:42', '146/500', '(남은시간 00:76:43)', '', None, '00:00:00'):
            self.assertIsNone(wb.remaining_seconds(bad), bad)

    def test_clock_today_and_tomorrow(self):
        now = 1795075200.0   # 2026-11-19 17:00 KST
        self.assertEqual(wb.clock(now + 3403, now), '17:56')
        self.assertEqual(wb.clock(now + 11 * 3600, now), '내일 04:00')

    def test_real_notice_is_read_by_windows_ocr(self):
        import os
        if os.name != 'nt': self.skipTest('Windows OCR')
        f = safety.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        w = f.worker('account2')[0]
        image = Image.open(ROOT / 'qa-native/world-boss-20261117/wb-settling-notice-20261119.png')
        at = w.world_boss.read_available_at(image)
        self.assertIsNotNone(at); self.assertAlmostEqual(at - time.time(), 3403, delta=30)


class NotSpawnedNotice(unittest.TestCase):
    def test_regen_notice_is_recognized_and_its_time_read(self):
        import os
        raw = Image.open(ROOT / 'qa-native/world-boss-20261117/wb-not-spawned-notice-20261119.png').convert('RGB')
        v = wb.WorldBossVision(ROOT / 'profiles', {}); v.enabled = True
        facts = v.facts(raw, raw.resize((1000, 562)))
        self.assertEqual((facts['state'], facts['reason']), ('wb_unavailable_regen', 'not_spawned'))
        self.assertIn('출현 전', wb.unavailable_text({'at': time.time() + 60, 'reason': 'not_spawned'}))
        if os.name == 'nt':
            f = safety.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
            at = f.worker('account1')[0].world_boss.read_available_at(raw)
            self.assertAlmostEqual(at - time.time(), 13127, delta=30)


class Flow(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def workers(self):
        return [self.f.worker(a)[0] for a in ACCOUNTS]

    def test_notice_records_time_closes_and_schedules_all_accounts(self):
        for w in self.workers():
            c = w.world_boss; w.streak = 2; done = Mock(); c.callback = done
            c.task = {'enabled': True, 'id': 'auto', 'day': wb.day(), 'phase': 'entry', 'played': 0}
            with patch.object(c, 'read_available_at', return_value=time.time() + 3403), \
                 patch.object(c, 'execute', return_value=True) as execute:
                c.tick(Observation('wb_unavailable', {'close_xy': [500, 339], 'reason': 'settling'}, {}), 100)
            self.assertEqual(execute.call_args.args[1], 'world_boss_close_notice')
            info = c.available_info(); self.assertIsNotNone(info)
            c.finish()
            self.assertGreater(c.task['auto_retry_at'], time.time() + 3300)
            detail = done.call_args.args[2]
            self.assertIn('결과 정산 중', detail); self.assertIn('부터 가능', detail); self.assertIn('남은 횟수 유지', detail)

    def test_auto_and_requests_wait_until_the_announced_time(self):
        for w in self.workers():
            w.store.flag(w.id, 'world_boss_auto', True)
            w.store.flag(w.id, 'world_boss_available_at', {'at': time.time() + 1800, 'reason': 'settling'})
            with patch.object(w, 'start_remote') as start:
                self.assertFalse(w.world_boss.maybe_auto(Observation('dungeon_home', {}, {}), 1))
            start.assert_not_called()
            state, detail = start_worker(w)
            self.assertEqual(state, 'existing'); self.assertIn('부터 가능', detail)
            done = Mock(); w.start_remote('cid', 'world_boss', done)
            self.assertEqual(done.call_args.args[1], 'cancelled'); self.assertIn('부터 가능', done.call_args.args[2])
            self.assertIn('부터 가능', str(menu(w.id[-1], w)))
            status = w.status()
            self.assertIn('부터 가능', readable_summary(status)['next_step'])

    def test_batch_start_shows_available_time_instead_of_accepted(self):
        import sqlite3, threading
        from types import SimpleNamespace
        from swmanager.remote import RemoteCommands
        from swmanager.channel_tools import handle
        ws = self.workers()
        ws[0].store.flag(ws[0].id, 'world_boss_available_at', {'at': time.time() + 3600, 'reason': 'not_spawned'})
        manager = SimpleNamespace(workers=ws, emergency=threading.Event(), cfg={})
        cmds = RemoteCommands.__new__(RemoteCommands); cmds.manager = manager; cmds.lock = threading.RLock()
        cmds.db = sqlite3.connect(':memory:', isolation_level=None)
        cmds.db.execute('create table commands(id text,owner text,account text,action text,expires real,status text,detail text)')
        text = str(handle(cmds, 'owner', '전체 월드보스 시작'))
        self.assertIn('출현 전', text); self.assertIn('부터 가능', text)
        queued = [r[0] for r in cmds.db.execute("select account from commands where action='world_boss'")]
        self.assertNotIn(ws[0].id, queued); self.assertEqual(len(queued), 2)

    def test_after_the_time_auto_runs_again(self):
        w = self.workers()[0]
        w.store.flag(w.id, 'world_boss_available_at', {'at': time.time() - 1, 'reason': 'settling'})
        self.assertIsNone(w.world_boss.available_info())


if __name__ == '__main__':
    unittest.main()
