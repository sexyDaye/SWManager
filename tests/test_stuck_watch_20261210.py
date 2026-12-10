"""Design 42 (2026-12-10): user identity switch request, stuck watch, diagnosis snapshot."""
import json
import logging
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from swmanager import identity_rotation as rot
from swmanager import stuck_watch as sw
from test_identity_rotation_20261209 import ACCOUNT, worker


def manager(tmp, workers=()):
    events = []
    return SimpleNamespace(cfg={'data_dir': tmp}, emergency=threading.Event(), daily_startup=None,
                           workers=list(workers),
                           store=SimpleNamespace(event=lambda kind, data: (events.append(data), len(events))[1]),
                           notifier=SimpleNamespace(submit=lambda *a: None), events=events)


class UserRequest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for target in (patch.object(rot, 'wa_pending', return_value=True),
                       patch('swmanager.morning_routine.active', return_value=False)):
            target.start()
            self.addCleanup(target.stop)

    def test_names_map_to_keys(self):
        self.assertEqual(rot.key_by_name(ACCOUNT, '훈익'), 'hunik')
        self.assertEqual(rot.key_by_name(ACCOUNT, '희옥'), 'default')
        self.assertIsNone(rot.key_by_name(ACCOUNT, '월드'))

    def test_request_skips_dwell_and_wa_daily_hold_then_switches(self):
        w = worker(control=threading.RLock(), name='3번 계정')
        m = manager(self.tmp.name, [w])
        text = rot.request_user(m, w, 'hunik', world_arena=True)
        self.assertIn('훈익 전환 후 월드아레나', text)
        r = rot.Rotation(m)
        row = rot.load(self.tmp.name)['account3']
        now = time.time()
        row['since'] = now - 60          # 1 minute on this account: the 60-min rule would wait
        self.assertEqual(r.decide(w, row, now), ('hunik', 'user request'))

    def test_request_waits_for_a_sale_and_records_the_hold(self):
        w = worker(control=threading.RLock(), name='3번 계정', operation={'kind': 'sale'})
        m = manager(self.tmp.name, [w])
        self.assertIn('기다리는 중', rot.request_user(m, w, 'hunik'))
        r = rot.Rotation(m)
        row = rot.load(self.tmp.name)['account3']
        self.assertIsNone(r.decide(w, row, time.time()))
        self.assertEqual(row['held']['for'], 'user request')

    def test_success_keeps_world_arena_for_after_the_restart(self):
        w = worker(control=threading.RLock(), name='3번 계정')
        m = manager(self.tmp.name, [w])
        rot.request_user(m, w, 'hunik', world_arena=True)
        r = rot.Rotation(m)
        with patch('swmanager.game_identity.request_restart'), patch('swmanager.game_identity.select'):
            w.pause = lambda reason: None
            r._finish(w, 'hunik', 'user request', 'default', ('훈익', 'kkang0049'), True, '')
        row = rot.load(self.tmp.name)['account3']
        self.assertNotIn('user_request', row)
        self.assertEqual(row['wa_after_switch'], 'hunik')

    def test_two_failures_drop_the_request(self):
        w = worker(control=threading.RLock(), name='3번 계정')
        m = manager(self.tmp.name, [w])
        rot.request_user(m, w, 'hunik')
        r = rot.Rotation(m)
        for _ in range(2):
            r._finish(w, 'hunik', 'user request', 'default', ('훈익', 'kkang0049'), False, 'x')
        self.assertNotIn('user_request', rot.load(self.tmp.name)['account3'])
        self.assertEqual(len(m.events), 1)

    def test_same_account_with_world_arena_starts_it_directly(self):
        w = worker(control=threading.RLock(), name='3번 계정')
        m = manager(self.tmp.name, [w])
        with patch('swmanager.world_arena_controls.start_worker', return_value=('ok', '30판 시작')) as start:
            self.assertIn('30판 시작', rot.request_user(m, w, 'default', world_arena=True))
        start.assert_called_once()


class Watch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def watch(self, workers):
        m = manager(self.tmp.name, workers)
        return sw.StuckWatch(m), m

    def test_snapshot_is_written(self):
        w = worker(name='3번 계정', history=[(time.time() - 120, 'open_repeat')])
        watch, _ = self.watch([w])
        out = watch.tick()
        saved = json.loads((Path(self.tmp.name) / 'diagnose.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['accounts']['account3']['state'], 'dungeon_home')
        self.assertAlmostEqual(out['accounts']['account3']['last_input_min'], 2.0, delta=0.2)

    def test_long_hold_alerts_once(self):
        w = worker(name='3번 계정')
        watch, m = self.watch([w])
        now = time.time()
        rot.save(self.tmp.name, {'account3': {'current': 'hunik', 'since': now - 7200,
                                              'held': {'why': 'remote request', 'for': 'rotation', 'since': now - 31 * 60}}})
        watch.tick(now)
        watch.tick(now + 30)
        self.assertEqual(len(m.events), 1)
        self.assertIn('remote request', m.events[0]['text'])

    def test_bounded_hold_does_not_alert(self):
        w = worker(name='3번 계정')
        watch, m = self.watch([w])
        now = time.time()
        rot.save(self.tmp.name, {'account3': {'current': 'hunik', 'since': now - 7200,
                                              'held': {'why': 'world arena batch', 'for': 'rotation', 'since': now - 3600}}})
        watch.tick(now)
        self.assertEqual(m.events, [])

    def test_bot_pause_alerts_after_15_minutes_user_pause_never(self):
        bot = worker(name='1번 계정', reason='unknown_screen_persisted')
        bot.id = 'account1'
        bot.paused.set()
        user = worker(name='2번 계정', reason='user_pause')
        user.id = 'account2'
        user.paused.set()
        watch, m = self.watch([bot, user])
        now = time.time()
        watch.tick(now)
        watch.tick(now + 14 * 60)
        self.assertEqual(m.events, [])
        watch.tick(now + 16 * 60)
        self.assertEqual(len(m.events), 1)
        self.assertIn('unknown_screen_persisted', m.events[0]['text'])

    def test_initial_entry_loop_rests_30_minutes(self):
        w = worker(name='3번 계정', remote_ticket={'id': 'initial-account3', 'action': 'dungeon:giant', 'initial': True},
                   initial_entry_failed_until=0)
        watch, m = self.watch([w])
        now = time.time()
        for step in range(0, 11 * 60, 30):
            watch.tick(now + step)
        self.assertEqual(len(m.events), 1)
        self.assertGreater(w.initial_entry_failed_until, time.monotonic() + 25 * 60)

    def test_repeated_background_error_alerts(self):
        watch, m = self.watch([])
        logger = logging.getLogger('stuck-watch-test')
        logger.addHandler(watch.errors)
        logger.propagate = False
        for _ in range(3):
            try:
                time.time() - None
            except TypeError:
                logger.exception('pass failed')
        watch.tick()
        self.assertEqual(len(m.events), 1)
        self.assertIn('TypeError', m.events[0]['text'])


if __name__ == '__main__':
    unittest.main()
