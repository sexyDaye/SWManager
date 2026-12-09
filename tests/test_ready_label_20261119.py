"""2026-11-19: '자동 관리 정지 유지' must not stay on a resumed account (all accounts)."""
import time
import unittest

import test_daily_startup_20261117 as fixture
from swmanager.reports import account_summary

NOW = 2000000000


def status(account, **extra):
    return dict(dict(id=account, summoner_name=account, state='unknown', arena_phase='drain', arena_inflight=True,
                     arena_opponent_pending=False, paused=False, reason='', last_seen=NOW, dungeon='dragon',
                     daily_startup={'phase': 'ready_paused', 'detail': '메인화면 접속 완료'}), **extra)


class Label(unittest.TestCase):
    def test_resumed_account_shows_its_work_not_paused_text(self):
        for account in ('account1', 'account2', 'account3'):
            c = account_summary(status(account), NOW)
            self.assertNotEqual(c['title'], '접속 준비 완료', account)
            self.assertNotIn('정지 유지', c['progress'])
            self.assertEqual(c['progress'], '아레나 진행 중')

    def test_really_paused_account_keeps_the_ready_paused_text(self):
        c = account_summary(status('account2', paused=True, arena_phase='', arena_inflight=False), NOW)
        self.assertEqual(c['title'], '접속 준비 완료')


class ReadyToManaged(unittest.TestCase):
    def setUp(self):
        self.base = fixture.DailyStartupTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.s = self.base.service

    def ready(self, w):
        w.daily_startup = {'phase': 'ready_paused', 'day': '2026-11-19'}
        w.state = 'arena_battle'; w.frame = {'state': 'arena_battle'}; w.last_image = object()
        w.last_image_seen = time.time(); w.streak = 3

    def test_released_pause_becomes_managed_all_accounts(self):
        for w in self.base.workers:
            self.ready(w); w.paused.clear(); w.store.flag(w.id, 'manual_pause', False)
            self.s.refresh(w)
            self.assertEqual(w.daily_startup['phase'], 'managed', w.id)
            self.assertIn('크리스탈 사용 안 함', w.daily_startup['detail'])

    def test_still_paused_or_unstable_stays_ready_paused(self):
        w = self.base.workers[0]; self.ready(w)
        w.store.flag(w.id, 'manual_pause', 'challenge_owned'); self.s.refresh(w)
        self.assertEqual(w.daily_startup['phase'], 'ready_paused')
        w.store.flag(w.id, 'manual_pause', False); w.paused.clear(); w.streak = 0; self.s.refresh(w)
        self.assertEqual(w.daily_startup['phase'], 'ready_paused')


if __name__ == '__main__':
    unittest.main()
