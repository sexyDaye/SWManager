"""2026-12-14 16:08~16:22 희옥 -> 칸다소바 user switch ("칸다소바 지금 바로 교대해서"): after the arena wings the
automatic Inferas batch (red energy >= 100) started and the switch waited for it; after 'dimension:stop' the Inferas
window stayed open and the switch waited on 'not in the village'. New automatic Inferas does not start while a user
switch is pending, and the switch folds an Inferas window like a dungeon repeat window."""
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from swmanager import identity_rotation as rot
from test_identity_rotation_20261209 import ACCOUNT, Decide, worker


class Pending(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def w(self, request=None, account=ACCOUNT):
        rot.save(self.tmp.name, {'account3': {'user_request': request}} if request else {})
        return SimpleNamespace(id='account3', account=dict(account), cfg={'data_dir': self.tmp.name})

    def test_pending_request(self):
        now = time.time()
        self.assertTrue(rot.user_switch_pending(self.w({'to': 'hunik', 'at': now - 60})))
        self.assertFalse(rot.user_switch_pending(self.w()))
        self.assertFalse(rot.user_switch_pending(self.w({'to': 'hunik', 'at': now - 4 * 3600})))   # expired
        self.assertFalse(rot.user_switch_pending(self.w({'to': 'default', 'at': now})))             # already there
        single = {k: v for k, v in ACCOUNT.items() if k not in {'identity_rotation', 'identities'}}
        self.assertFalse(rot.user_switch_pending(self.w({'to': 'hunik', 'at': now}, single)))      # no rotation

    def test_auto_inferas_waits_for_the_switch(self):
        from swmanager.dimension import DimensionCycle
        w = self.w({'to': 'hunik', 'at': time.time()})
        cycle = DimensionCycle.__new__(DimensionCycle)
        cycle.w = w
        cycle.task = {}
        ev = SimpleNamespace(is_set=lambda: False)
        w.__dict__.update(activity=SimpleNamespace(active=False), paused=ev, emergency=ev, stop=ev,
                          store=SimpleNamespace(flag=lambda i, n, v=None: None, unresolved=lambda i: False),
                          operation=None, remote_ticket=None, tower_cycle=SimpleNamespace(active=False))
        w.cfg['mode'] = 'live'
        o = SimpleNamespace(state='dungeon_home', facts={'red_energy': 120})
        self.assertFalse(cycle.auto_ready(o))


class Fold(unittest.TestCase):
    def test_inferas_window_is_folded_before_the_list(self):
        seen = {'facts': {'state': 'dimension_running', 'region': 'inferath'}}
        with patch('swmanager.startup_login.screen', side_effect=lambda w, im: dict(seen['facts'])):
            ex = rot.reader(SimpleNamespace(id='account3'), ('희옥', 'Wenycurebe'), 'hunik', {}, ocr=lambda im: [])
            f = ex(Image.new('RGB', (1920, 1080)))
        self.assertEqual((f['startup_action'], f['startup_xy']), ('identity_fold', [934, 79]))


class Hold(unittest.TestCase):
    setUp = Decide.setUp

    def test_open_inferas_window_does_not_hold_a_user_switch(self):
        now = time.time()
        w = worker(state='dimension_running')
        self.assertEqual(self.rotation.decide(w, {'since': now, 'user_request': {'to': 'hunik', 'at': now}}, now)[0],
                         'hunik')

    def test_hourly_rotation_still_waits_for_the_window(self):
        now = time.time()
        self.assertIsNone(self.rotation.decide(worker(state='dimension_running'), {'since': now - 3 * 3600}, now))

    def test_running_inferas_batch_still_holds(self):
        now = time.time()
        w = worker(state='dimension_running', dimension_cycle=SimpleNamespace(active=True))
        self.assertIsNone(self.rotation.decide(w, {'since': now, 'user_request': {'to': 'hunik', 'at': now}}, now))


if __name__ == '__main__':
    unittest.main()
