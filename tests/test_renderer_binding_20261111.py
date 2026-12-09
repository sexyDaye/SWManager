"""2026-11-11: concurrent nemu_connect calls returned one shared handle, so
account3 read account2's screen. A VM must never read through another's handle."""
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from rta_local import renderer as R


def frame(seed, size=(320, 240)):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8))


class FakeApi:
    """Mimics the DLL: every connect returns the same handle, like the race did."""
    def __init__(self, handle=3):
        self.handle = handle
        self.disconnected = []
        self.nemu_connect = mock.Mock(side_effect=lambda root, index: self.handle)
        self.nemu_disconnect = mock.Mock(side_effect=self.disconnected.append)
        self.nemu_capture_display = mock.Mock(side_effect=self.capture)

    def capture(self, handle, display, length, width, height, buffer):
        width._obj.value, height._obj.value = 320, 240
        return 0


class RendererBindingTests(unittest.TestCase):
    def setUp(self):
        R._OWNERS.clear()
        self.addCleanup(R._OWNERS.clear)

    def renderer(self, index):
        return R.MuMuRenderer(Path('C:/MuMu'), Path('C:/MuMu/x.dll'), index)

    def test_shared_handle_is_refused_and_not_disconnected(self):
        api = FakeApi()
        with mock.patch.object(R.ctypes, 'CDLL', return_value=api):
            first, second = self.renderer(1), self.renderer(2)
            first._open()
            with self.assertRaisesRegex(OSError, 'shared'):
                second._open()
            self.assertEqual(second.handle, 0)
            second._close()
            self.assertEqual(api.disconnected, [])  # VM 1 keeps its connection
            self.assertIs(R._OWNERS[3], first)
            first._close()
            self.assertEqual(api.disconnected, [3])

    def test_read_falls_back_to_adb_when_handle_is_shared(self):
        api = FakeApi()
        own = frame(2)
        with mock.patch.object(R.ctypes, 'CDLL', return_value=api):
            first, second = self.renderer(1), self.renderer(2)
            first._open()
            baseline = (own, 0, 0)
            self.assertIs(second.read(lambda: baseline), baseline)
            self.assertEqual(second.handle, 0)
            self.assertGreater(second.retry_at, 0)

    def test_dll_calls_are_serialized(self):
        inside, peak = [0], [0]
        lock = threading.Lock()

        def connect(root, index):
            with lock:
                inside[0] += 1
                peak[0] = max(peak[0], inside[0])
            threading.Event().wait(.02)
            with lock:
                inside[0] -= 1
            return 10 + index

        api = FakeApi()
        api.nemu_connect = mock.Mock(side_effect=connect)
        with mock.patch.object(R.ctypes, 'CDLL', return_value=api):
            renderers = [self.renderer(i) for i in range(3)]
            threads = [threading.Thread(target=r._open) for r in renderers]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(peak[0], 1)
        self.assertEqual(sorted(r.handle for r in renderers), [10, 11, 12])

    def test_reverify_drops_a_renderer_that_shows_another_static_screen(self):
        r = self.renderer(2)
        r.handle = 7
        R._OWNERS[7] = r
        r.api = FakeApi()
        r.verify_at = 0
        r.async_reverify = False   # these cases check the identity rule itself
        own, foreign = frame(1), frame(9)
        with mock.patch.object(r, '_capture', return_value=foreign):
            result = r.read(lambda: (own, 0, 0))
        self.assertIsNone(result)  # caller reads ADB itself
        self.assertEqual(r.handle, 0)

    def test_reverify_tolerates_battle_animation(self):
        r = self.renderer(1)
        r.handle = 8
        R._OWNERS[8] = r
        r.api = FakeApi()
        r.verify_at = 0
        r.async_reverify = False   # these cases check the identity rule itself
        reads = iter([(frame(1), 0, 0), (frame(2), 0, 0)])  # ADB itself moving
        with mock.patch.object(r, '_capture', return_value=frame(3)):
            result = r.read(lambda: next(reads))
        self.assertIsNotNone(result)
        self.assertEqual(r.handle, 8)
        self.assertGreater(r.verify_at, 0)

    def test_reverify_match_keeps_fast_capture(self):
        r = self.renderer(0)
        r.handle = 9
        R._OWNERS[9] = r
        r.api = FakeApi()
        r.verify_at = 0
        r.async_reverify = False   # these cases check the identity rule itself
        own = frame(4)
        with mock.patch.object(r, '_capture', return_value=own):
            r.read(lambda: (own, 0, 0))
            self.assertGreater(r.verify_at, R.time.monotonic() + R.REVERIFY_SECONDS - 5)
            fast = r.read(lambda: self.fail('no ADB between checks'))
        self.assertIs(fast[0], own)


if __name__ == '__main__':
    unittest.main()


class EnergyHoldWorldArenaCardTests(unittest.TestCase):
    def test_world_arena_card_is_not_titled_energy_wait(self):
        from swmanager.reports import readable_summary
        status = {'account': 'account1', 'energy_hold': True, 'paused': False, 'state': 'world_arena_lobby',
                  'world_arena': {'enabled': True, 'remaining': 28}, 'recharge_min_crystals': 2000}
        card = readable_summary(status)
        self.assertNotEqual(card.get('headline'), '번개 회복 대기')
        self.assertNotEqual(card.get('badge'), '번개 회복 대기')

    def test_energy_wait_card_stays_without_world_arena(self):
        from swmanager.reports import readable_summary
        status = {'account': 'account1', 'energy_hold': True, 'paused': False, 'state': 'running',
                  'recharge_min_crystals': 2000}
        self.assertEqual(readable_summary(status).get('headline'), '번개 회복 대기')


class WorldArenaOutsideScreenTests(unittest.TestCase):
    """09:00 account3: an 'active' run sat on a shop ad and ignored a new request."""
    def cycle(self, pending=None, route=True):
        from types import SimpleNamespace
        from swmanager.world_arena_live import WorldCycle
        controller = SimpleNamespace(budget=SimpleNamespace(data={'pending': pending}), data={},
                                     account='account3', planner=object())
        c = SimpleNamespace(
            w=SimpleNamespace(id='account3', cfg={'input_backend': 'mumu_direct'}),
            runtime=SimpleNamespace(controller=controller, pending=None),
            task={'enabled': True, 'batch_request': {'limit': 30, 'until_empty': True}},
            save=mock.Mock(), OUTSIDE_REARM_SECONDS=WorldCycle.OUTSIDE_REARM_SECONDS,
            lobby_entry=SimpleNamespace(describe=lambda image, service: (
                {'action': 'rta_close_promotion'} if route else None)))
        for name in ('nothing_in_flight', 'arm_resume_entry', 'rearm_entry_when_outside'):
            setattr(c, name, getattr(WorldCycle, name).__get__(c))
        return c

    def test_outside_screen_rearms_entry_after_grace(self):
        c = self.cycle()
        unknown = {'stage': 'unknown', 'verified': False}
        self.assertFalse(c.rearm_entry_when_outside(None, unknown))
        c.outside_since -= 21
        self.assertTrue(c.rearm_entry_when_outside(None, unknown))
        self.assertEqual(c.task['start_requested']['batch'], 30)
        self.assertTrue(c.task['start_requested']['until_empty'])

    def test_match_in_flight_never_leaves(self):
        c = self.cycle(pending={'id': 'm1'})
        unknown = {'stage': 'unknown', 'verified': False}
        c.rearm_entry_when_outside(None, unknown)
        c.outside_since = 0
        self.assertFalse(c.rearm_entry_when_outside(None, unknown))
        self.assertNotIn('start_requested', c.task)

    def test_unrecognized_screen_waits(self):
        c = self.cycle(route=False)
        unknown = {'stage': 'unknown', 'verified': False}
        c.rearm_entry_when_outside(None, unknown)
        c.outside_since -= 60
        self.assertFalse(c.rearm_entry_when_outside(None, unknown))

    def test_lobby_resets_grace(self):
        c = self.cycle()
        c.rearm_entry_when_outside(None, {'stage': 'unknown'})
        c.rearm_entry_when_outside(None, {'stage': 'lobby', 'verified': True})
        self.assertIsNone(c.outside_since)

    def test_repeated_request_outside_walks_back(self):
        from swmanager.world_arena_live import WorldCycle
        c = self.cycle()
        c.active = True
        c.last_facts = {'stage': 'unknown', 'verified': False}
        c.adapter = mock.Mock(capabilities=WorldCycle.REQUIRED_FACTS)
        c.REQUIRED_FACTS = WorldCycle.REQUIRED_FACTS
        c.w.cfg['world_arena_validation_accounts'] = ['account3']
        message = WorldCycle.request_batch_start(c, 30, until_empty=True)
        self.assertIn('로비로 돌아가', message)
        self.assertIn('start_requested', c.task)


class AsyncRecheckTests(unittest.TestCase):
    """2026-11-12: the identity recheck runs beside capture (no ADB delay)."""
    def setUp(self):
        R._OWNERS.clear()
        self.addCleanup(R._OWNERS.clear)

    def test_capture_is_immediate_and_a_foreign_screen_still_drops_the_renderer(self):
        r = R.MuMuRenderer(Path('C:/MuMu'), Path('C:/MuMu/x.dll'), 2)
        r.handle = 7; R._OWNERS[7] = r; r.api = FakeApi(); r.verify_at = 0
        own, foreign = frame(1), frame(9)
        slow = threading.Event()
        def adb():
            slow.wait(1)                 # ADB is slow; capture must not wait for it
            return (own, 0, 0)
        with mock.patch.object(r, '_capture', return_value=foreign):
            result = r.read(adb)
            self.assertIs(result[0], foreign)          # renderer frame, at once
            slow.set()
            for _ in range(100):
                if r.handle == 0: break
                threading.Event().wait(.02)
        self.assertEqual(r.handle, 0)                  # mismatch found in the background
        self.assertGreater(r.retry_at, 0)
