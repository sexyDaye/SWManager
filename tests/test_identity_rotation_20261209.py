"""Design 40 (2026-12-09): slot 3 rotates 희옥 / 훈익 in the game every hour, never inside a World Arena batch."""
import json
import tempfile
import threading
import numpy as np
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from swmanager import identity_rotation as rot

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / 'tests/data/account-switch-20261209'
ACCOUNT = {'id': 'account3', 'summoner_name': '희옥', 'hive_id': 'Wenycurebe',
           'identity_rotation': {'enabled': True, 'minutes': 60},
           'identities': {'hunik': {'summoner_name': '훈익', 'hive_id': 'kkang0049'}}}


def shot(name):
    return Image.open(SHOTS / (name + '.jpg')).convert('RGB')


class Screens(unittest.TestCase):
    """Real captures of the in-game switch (12-09 17:4x, 1920x1080)."""
    @classmethod
    def setUpClass(cls):
        from swmanager.daily_missions import ocr_lines
        cls.lines = {n: ocr_lines(shot(n)) for n in ('settings', 'list-hunik-selected', 'list-heeok-selected')}

    def read(self, name, hive):
        return rot.read_switch(shot(name), self.lines[name], hive)

    def test_settings_other_account_button(self):
        f = self.read('settings', 'Wenycurebe')
        self.assertEqual(f['startup_action'], 'identity_other_login')
        x, y = f['startup_xy']
        self.assertTrue(560 <= x <= 680 and 215 <= y <= 245, f)     # '다른 계정 로그인', not '로그아웃' (y 300)

    def test_list_picks_target_row_by_hive_id_then_confirms(self):
        f = self.read('list-hunik-selected', 'Wenycurebe')           # 희옥 not yet selected
        self.assertEqual(f['startup_action'], 'identity_pick')
        x, y = f['startup_xy']
        self.assertLess(x, 560)                                       # far from '기록 삭제' (x >= 620)
        self.assertTrue(290 <= y <= 330, f)
        f = self.read('list-heeok-selected', 'Wenycurebe')
        self.assertEqual(f['startup_action'], 'identity_confirm')
        x, y = f['startup_xy']
        self.assertTrue(470 <= x <= 530 and 480 <= y <= 510, f)     # '선택 완료' (button 430-570 x 470-520)

    def test_other_direction(self):
        self.assertEqual(self.read('list-hunik-selected', 'kkang0049')['startup_action'], 'identity_confirm')
        self.assertEqual(self.read('list-heeok-selected', 'kkang0049')['startup_action'], 'identity_pick')

    def test_unknown_hive_id_never_taps(self):
        f = self.read('list-hunik-selected', 'nobody')
        self.assertNotIn('startup_action', f)
        self.assertEqual(f['state'], 'identity_account_list')

    def test_village_profile_only_while_the_current_name_is_shown(self):
        from swmanager.game_identity import read_name
        # 12-10: 훈익 was renamed 칸다소바; the old '훈익' picture lives on as a test fixture.
        templates = {k: np.asarray(Image.open(p).convert('L')) for k, p in (
            ('default', ROOT / 'profiles/templates/identity/account3-default.png'),
            ('hunik', ROOT / 'tests/fixtures/identity-account3-hunik-old.png'))}
        w = SimpleNamespace(id='account3')
        with patch('swmanager.startup_login.screen', return_value={'state': 'dungeon_home'}):
            to_heeok = rot.reader(w, ('희옥', 'Wenycurebe'), 'hunik', templates, ocr=lambda im: [])
            f = to_heeok(shot('village-hunik'))
            self.assertEqual((f['startup_action'], f['startup_xy']), ('identity_profile', [60, 52]))
            self.assertEqual(to_heeok(shot('village-heeok')), {})       # target reached: the login route ends
        self.assertEqual(read_name(shot('village-heeok'), templates)[0], 'default')

    def test_repeat_window_is_folded_first_only_before_the_list(self):
        w = SimpleNamespace(id='account3')
        lines = {'n': []}
        seen = {'facts': {'state': 'running', 'existing_game': True}}
        with patch('swmanager.startup_login.screen', side_effect=lambda w, im: dict(seen['facts'])):
            ex = rot.reader(w, ('희옥', 'Wenycurebe'), 'hunik', {}, ocr=lambda im: lines['n'])
            f = ex(Image.new('RGB', (1920, 1080)))
            self.assertEqual((f['startup_action'], f['startup_xy']), ('identity_fold', [934, 79]))
            seen['facts'] = {}
            lines['n'] = [{'text': '계정 선택', 'words': [{'x': 870, 'y': 99, 'width': 180, 'height': 40}]},
                          {'text': '선택 완료', 'words': [{'x': 877, 'y': 931, 'width': 170, 'height': 40}]}]
            ex(Image.new('RGB', (1920, 1080), (90, 60, 30)))         # the account list was seen (another screen)
            seen['facts'] = {'state': 'running', 'existing_game': True}
            lines['n'] = []
            self.assertEqual(ex(Image.new('RGB', (1920, 1080), (200, 200, 200))), {})  # the target's screen: never folded

    def test_unchanged_screen_is_read_by_ocr_once(self):
        # design 41: OCR costs ~0.9 s; the login route reads each screen three times.
        calls = []
        with patch('swmanager.startup_login.screen', side_effect=lambda w, im: {}):
            ex = rot.reader(SimpleNamespace(id='account3'), ('희옥', 'Wenycurebe'), 'hunik', {},
                            ocr=lambda im: calls.append(1) or [])
            for _ in range(3):
                ex(Image.new('RGB', (1920, 1080), (10, 20, 30)))
            ex(Image.new('RGB', (1920, 1080), (200, 100, 50)))
        self.assertEqual(len(calls), 2)


def worker(**kw):
    store = {}
    w = SimpleNamespace(
        id='account3', account=dict(ACCOUNT, identity=kw.pop('identity', None)), state='dungeon_home', streak=3,
        expected=None, operation=None, remote_ticket=None, boot_preparing=False, reason='',
        paused=threading.Event(), stop=threading.Event(),
        store=SimpleNamespace(flag=lambda i, n, v=None: store.get(n), unresolved=lambda i: []),
        world_cycle=SimpleNamespace(active=False, task={}),
        dimension_cycle=SimpleNamespace(active=False), dimension_arena=SimpleNamespace(task={}),
        world_boss=SimpleNamespace(active=False), activity=SimpleNamespace(active=False, task={}),
        arena_cycle=SimpleNamespace(phase='', request=None))
    for k, v in kw.items():
        setattr(w, k, v)
    return w


class Decide(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manager = SimpleNamespace(cfg={'data_dir': self.tmp.name}, emergency=threading.Event(),
                                       daily_startup=None, workers=[])
        self.rotation = rot.Rotation(self.manager)
        patcher = patch.object(rot, 'wa_pending', return_value=False)
        self.wa = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch('swmanager.morning_routine.active', return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_switches_after_an_hour_to_the_next_account(self):
        w = worker()
        now = time.time()
        self.assertIsNone(self.rotation.decide(w, {'since': now - 50 * 60}, now))
        self.assertEqual(self.rotation.decide(w, {'since': now - 61 * 60}, now), ('hunik', 'rotation'))
        self.assertEqual(self.rotation.decide(worker(identity='hunik'), {'since': now - 61 * 60}, now),
                         ('default', 'rotation'))

    def test_a_running_normal_dungeon_does_not_hold(self):
        now = time.time()
        self.assertEqual(self.rotation.decide(worker(state='running', expected={'running'}), {'since': now - 61 * 60}, now),
                         ('hunik', 'rotation'))

    def test_automatic_dungeon_entry_does_not_hold_but_a_user_request_does(self):
        # 2026-12-10 14:1x 훈익: the 'initial' entry could not find the portal and was re-armed every 30 s.
        now = time.time()
        auto = worker(remote_ticket={'id': 'initial-account3', 'action': 'dungeon:giant', 'initial': True},
                      expected={'dungeon_world'})
        self.assertEqual(self.rotation.decide(auto, {'since': now - 61 * 60}, now), ('hunik', 'rotation'))
        user = worker(remote_ticket={'id': 'r1', 'action': 'dungeon:giant'})
        self.assertIsNone(self.rotation.decide(user, {'since': now - 61 * 60}, now))

    def test_switch_start_drops_the_automatic_entry(self):
        auto = worker(remote_ticket={'id': 'initial-account3', 'action': 'dungeon:giant', 'initial': True},
                      expected={'dungeon_world'}, control=threading.RLock())
        with patch.object(rot.threading, 'Thread') as thread:
            self.rotation.start(auto, 'hunik', 'rotation')
        rot.RUNNING.discard(auto.id)
        self.assertIsNone(auto.remote_ticket); self.assertIsNone(auto.expected)
        thread.return_value.start.assert_called_once()

    def test_world_arena_batch_holds_the_account(self):
        now = time.time()
        for w, why in ((worker(world_cycle=SimpleNamespace(active=True, task={})), 'batch'),
                       (worker(world_cycle=SimpleNamespace(active=False, task={'start_requested': True})), 'request'),
                       (worker(dimension_cycle=SimpleNamespace(active=True)), 'red energy'),
                       (worker(world_boss=SimpleNamespace(active=True)), 'boss'),
                       (worker(tower_cycle=SimpleNamespace(active=True, task={'mode': 'normal', 'current_floor': 9})), 'trial tower'),
                       (worker(state='dimension_running'), 'not village'),
                       (worker(state='arena_battle'), 'arena screen'),
                       (worker(operation={'kind': 'sale'}), 'sale')):
            with self.subTest(why):
                self.assertIsNone(self.rotation.decide(w, {'since': now - 3 * 3600}, now))

    def test_current_accounts_world_arena_start_comes_first(self):
        now = time.time()
        self.wa.side_effect = lambda m, a, key, now=None: key == 'default'
        self.assertIsNone(self.rotation.decide(worker(), {'since': now - 3 * 3600}, now))

    def test_other_accounts_world_arena_due_visits_early(self):
        now = time.time()
        self.wa.side_effect = lambda m, a, key, now=None: key == 'hunik'
        w = worker()
        self.assertIsNone(self.rotation.decide(w, {'since': now - 10 * 60}, now))
        self.assertEqual(self.rotation.decide(w, {'since': now - 16 * 60}, now), ('hunik', 'world arena due'))

    def test_failures_back_off_and_stop_for_the_day(self):
        now = time.time()
        w = worker()
        self.assertIsNone(self.rotation.decide(w, {'since': now - 3 * 3600, 'last_fail': now - 60}, now))
        self.assertIsNone(self.rotation.decide(w, {'since': now - 3 * 3600, 'fail_day': rot.today(), 'fails': 4}, now))

    def test_disabled_or_single_account_never_rotates(self):
        now = time.time()
        w = worker()
        w.account['identity_rotation'] = {'enabled': False}
        self.assertIsNone(self.rotation.decide(w, {'since': now - 3 * 3600}, now))


class VillageChores(unittest.TestCase):
    """2026-12-17: window 3 had no mailbox since 12-16 and unread exploration; the routine armed only after own switches."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manager = SimpleNamespace(cfg={'data_dir': self.tmp.name}, emergency=threading.Event(),
                                       daily_startup=None, workers=[])
        self.rotation = rot.Rotation(self.manager)
        for target, value in ((rot, 'wa_pending'),):
            p = patch.object(target, value, return_value=False); p.start(); self.addCleanup(p.stop)
        p = patch('swmanager.morning_routine.active', return_value=False); p.start(); self.addCleanup(p.stop)
        p = patch('swmanager.daily_startup.load_settings', return_value={'morning_routine': True}); p.start()
        self.addCleanup(p.stop)

    def test_chores_hold_the_switch(self):
        now = time.time()
        busy = SimpleNamespace(task={'enabled': True})
        for kw in ({'exploration_cycle': SimpleNamespace(active=True)}, {'mailbox_cycle': busy},
                   {'daily_cycle': busy}, {'village_cycle': busy}):
            with self.subTest(list(kw)[0]):
                self.assertIsNone(self.rotation.decide(worker(**kw), {'since': now - 3 * 3600}, now))
        idle = SimpleNamespace(task={'enabled': False})
        self.assertEqual(self.rotation.decide(worker(mailbox_cycle=idle, village_cycle=idle,
                                                     exploration_cycle=SimpleNamespace(active=False)),
                                              {'since': now - 3 * 3600}, now), ('hunik', 'rotation'))

    def test_routine_runs_once_a_day_for_whoever_is_in_the_slot(self):
        with patch('swmanager.morning_routine.task', return_value={'day': '2026-12-16'}):
            self.assertTrue(self.rotation.routine_due(worker()))
            # Its World Arena daily start comes first; a running batch is not interrupted.
            self.assertFalse(self.rotation.routine_due(worker(world_cycle=SimpleNamespace(active=True, task={}))))
            with patch.object(rot, 'wa_pending', return_value=True):
                self.assertFalse(self.rotation.routine_due(worker()))
        with patch('swmanager.morning_routine.task', return_value={'day': rot.today()}):
            self.assertFalse(self.rotation.routine_due(worker()))
        with patch('swmanager.daily_startup.load_settings', return_value={'morning_routine': False}), \
                patch('swmanager.morning_routine.task', return_value={}):
            self.assertFalse(self.rotation.routine_due(worker()))


class Wiring(unittest.TestCase):
    def test_wa_daily_marker_per_game_account(self):
        from swmanager.wa_daily_auto import marker_key
        self.assertEqual(marker_key(SimpleNamespace(id='account3', account={'id': 'account3'})), 'account3')
        self.assertEqual(marker_key(SimpleNamespace(id='account3', account={'id': 'account3', 'identity': 'hunik'})),
                         'account3#hunik')
        self.assertEqual(rot.marker_key({'id': 'account3', 'identity': 'hunik'}, 'default'), 'account3')

    def test_identity_keeps_the_original_hive_id(self):
        from swmanager.game_identity import apply
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'game-identity.json').write_text(json.dumps({'account3': 'hunik'}), encoding='utf-8')
            cfg = apply({'data_dir': d, 'accounts': [json.loads(json.dumps(ACCOUNT))]})
        a = cfg['accounts'][0]
        self.assertEqual((a['hive_id'], a['default_hive_id']), ('kkang0049', 'Wenycurebe'))
        self.assertEqual(rot.target_of(a, 'default'), ('희옥', 'Wenycurebe'))
        self.assertEqual(rot.target_of(a, 'hunik'), ('훈익', 'kkang0049'))

    def test_routine_dungeon_follows_the_account(self):
        from swmanager.morning_routine import routine_dungeon
        self.assertEqual(routine_dungeon(SimpleNamespace(account={})), 'death')
        self.assertEqual(routine_dungeon(SimpleNamespace(account={'morning_routine_dungeon': 'giant'})), 'giant')


if __name__ == '__main__':
    unittest.main()
