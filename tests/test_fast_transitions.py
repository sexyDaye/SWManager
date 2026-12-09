import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from swmanager.vision import Recognizer
from swmanager.windows_input import WindowsInputError
from tests import test_safety as fixtures
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

class FastTransitionTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.SafetyTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.worker = fixture.w
        self.worker.cfg.update(poll_seconds=5, active_poll_seconds=.15)

    def test_ready_screens_and_pending_transitions_are_fast(self):
        for state in ('finished', 'sell_select', 'sell_confirm', 'sold', 'restart',
                      'charge_method', 'shop', 'purchase_confirm', 'purchase_done', 'loading'):
            self.worker.state = state
            self.assertEqual(self.worker.poll_delay(), .15)
        self.worker.state = 'running'
        self.assertEqual(self.worker.poll_delay(), 5)
        self.worker.expected = {'running'}
        self.assertEqual(self.worker.poll_delay(), .15)

    def test_low_energy_gets_fast_followup_without_changing_purchase_policy(self):
        self.worker.state = 'running'
        self.worker.last_energy = '99'
        self.assertEqual(self.worker.poll_delay(), .15)
        self.worker.last_energy = '100'
        self.assertEqual(self.worker.poll_delay(), 5)
        self.worker.paused.set()
        self.assertEqual(self.worker.poll_delay(), 5)

    def test_owned_routes_are_fast_on_otherwise_idle_frames(self):
        worker = self.worker
        worker.state = 'running'
        for cycle in (worker.activity, worker.exploration_cycle):
            cycle.task['enabled'] = True
            self.assertEqual(worker.poll_delay(), .15)
            cycle.task['enabled'] = False
        worker.arena_cycle.phase = 'return'
        self.assertEqual(worker.poll_delay(), .15)
        worker.arena_cycle.phase = ''
        worker.world_cycle = SimpleNamespace(active=False, task={'start_requested': True})
        self.assertEqual(worker.poll_delay(), .15)
        worker.world_cycle.task.clear()
        self.assertEqual(worker.poll_delay(), 5)

    def test_passive_waits_and_input_blocks_keep_idle_poll(self):
        worker = self.worker
        worker.state = 'world_arena_waiting'
        self.assertEqual(worker.poll_delay(), 5)
        worker.state = 'dungeon_home'
        worker.remote_ticket = {'phase': 'energy_wait'}
        self.assertEqual(worker.poll_delay(), 5)
        worker.expected = {'running'}
        self.assertEqual(worker.poll_delay(), .15)
        worker.user_wait_reason = 'windows_user_active'
        self.assertEqual(worker.poll_delay(), 5)
        worker.user_wait_reason = ''
        worker.emergency.set()
        self.assertEqual(worker.poll_delay(), 5)

    def test_active_cadence_subtracts_scan_time_on_both_backends(self):
        worker = self.worker
        worker.state = 'finished'
        for backend, elapsed, delay in (('mumu_direct', .1, .05), ('windows', .1, .05),
                                        ('windows', .3, .01)):
            with self.subTest(backend=backend, elapsed=elapsed):
                worker.cfg['input_backend'] = backend
                worker.stop.clear()
                with patch.object(worker, 'tick') as tick, patch.object(
                    worker.stop, 'wait', side_effect=lambda _: worker.stop.set()
                ) as wait, patch('swmanager.engine.time.monotonic', side_effect=[0, elapsed]):
                    worker.run()
                tick.assert_called_once()
                self.assertAlmostEqual(wait.call_args.args[0], delay)

    def test_frame_expiry_keeps_existing_wait_and_never_replays_input(self):
        worker = self.worker
        with patch.object(worker, 'tick', side_effect=WindowsInputError('windows_frame_expired')) as tick, patch.object(
            worker.stop, 'wait', side_effect=lambda _: worker.stop.set()
        ) as wait:
            worker.run()
        tick.assert_called_once()
        wait.assert_called_once_with(5)
        self.assertEqual(worker.user_wait_reason, 'windows_frame_expired')
        self.assertFalse(worker.device.taps)

    def test_resize_cache_is_per_frame_and_each_size_used_once(self):
        root = Path(__file__).parents[1]
        rec = Recognizer(root/'profiles/account2.json')
        original_resize = Image.Image.resize
        with Image.open(root/'captures/windows-shop-small-regression.png') as image:
            sizes = Counter()
            def resize(source, size, *args, **kwargs):
                if source is image: sizes[tuple(size)] += 1
                return original_resize(source, size, *args, **kwargs)
            with patch.object(Image.Image, 'resize', resize):
                first = rec.recognize(image)
                self.assertTrue(sizes)
                # 2026-11-11 speed: the shared 1000x562 frame is resized once
                # per captured frame (cached across recognitions); other
                # profile scales resample only ROI boxes, never the full frame.
                self.assertEqual(sizes[(1000, 562)], 1)
                full = {tuple(s) for s in [(626, 352), (878, 494), (1002, 564), (1009, 567)]}
                self.assertFalse(full & set(sizes))
                rec.recognize(image)
                self.assertEqual(sizes[(1000, 562)], 1)
            self.assertEqual(first.state, 'shop')
            self.assertEqual(first.facts['balance'], '1761')

    def test_fresh_capture_serves_as_second_frame_and_changed_pixels_block_input(self):
        from swmanager.vision import Observation
        self.worker.cfg['paired_frame_confirmation'] = True
        self.worker.rec.observation = Observation('finished', {}, {})
        self.worker.tick(0)
        self.assertEqual(len(self.worker.device.taps), 1)
        self.assertEqual(self.worker.rec.calls, 2)
        fixture = fixtures.SafetyTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.w.cfg['paired_frame_confirmation'] = True
        fixture.rec.observation = Observation('finished', {}, {})
        fixture.rec.changed = Observation('running', {}, {})
        fixture.w.tick(0)
        self.assertEqual(fixture.adb.taps, [])

    def test_hovered_additional_sale_confirmation_all_accounts(self):
        root = Path(__file__).parents[1]
        with Image.open(root/'captures/windows-sale-warning-hover-regression.png') as image:
            for n in (1, 2, 3):
                result = Recognizer(root/f'profiles/account{n}.json').recognize(image)
                self.assertEqual(result.state, 'sale_warning')
                self.assertEqual(result.facts['warning_confirmed'], 'true')

    def test_small_completed_result_all_accounts(self):
        root = Path(__file__).parents[1]
        with Image.open(root/'captures/windows-sold-result-regression.png') as image:
            for n in (1, 2, 3):
                result = Recognizer(root/f'profiles/account{n}.json').recognize(image)
                self.assertIn(result.state, {'finished', 'sold'})

    def test_exploration_pause_dialog_is_distinct_from_purchase_all_accounts(self):
        root = Path(__file__).parents[1]
        with Image.open(root/'captures/windows-battle-continue-regression.png') as image:
            for n in (1, 2, 3):
                result = Recognizer(root/f'profiles/account{n}.json').recognize(image)
                self.assertEqual(result.state, 'battle_continue_confirm')
                self.assertEqual(self.worker.plan(result)[0], 'wait')
