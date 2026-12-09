import copy
import json
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from swmanager.windows_input import (Window, WindowsMouse, WindowsInputError,
                                     MouseCoordinator, viewport, resolve_window, make_devices)
from swmanager.engine import validate_config
import test_safety as fixtures


class TimedTurnPriorityTests(unittest.TestCase):
    def test_only_other_account_yields_during_live_lease(self):
        c=MouseCoordinator()
        with patch('swmanager.windows_input.time.monotonic',return_value=10):
            c.prioritize('account1',.3)
            self.assertFalse(c.yields('account1'));self.assertTrue(c.yields('account2'))
        with patch('swmanager.windows_input.time.monotonic',return_value=10.31):
            self.assertFalse(c.yields('account2'))

    def test_priority_rejects_new_transaction_without_mouse_input(self):
        c=MouseCoordinator();c.prioritize('account1')
        mouse=WindowsMouse({'id':'account2'},{},desktop=object(),coordinator=c)
        with self.assertRaisesRegex(WindowsInputError,'windows_realtime_yield'):
            with mouse.transaction():self.fail('ordinary transaction must yield')


class Desktop:
    def __init__(self):
        self.items = [Window(i+1, 100+i, 'Android Device'+('-'+str(i) if i else ''),
                             'MuMuNxDevice.exe', (-1000+i*100, 100, 265+i*100, 852), 96)
                      for i in range(3)]
        self.active = 1
        self.last = 10
        self.held = False
        self.f8 = False
        self.blocked = False
        self.moves = []
        self.downs = self.ups = 0
        self.focus_error = False
        self.move_hook = None
        self.grab_hook = None
        self.down_error = False
    def windows(self): return list(self.items)
    def window(self, hwnd): return next(w for w in self.items if w.handle == hwnd)
    def foreground(self): return self.active
    def focus(self, hwnd, timeout):
        if self.focus_error: raise WindowsInputError('windows_focus_denied')
        self.active = hwnd
    def virtual_screen(self): return (-1920, 0, 4480, 1440)
    def target_at(self, xy): return 99 if self.blocked else self.active
    def last_input(self): return self.last
    def idle_seconds(self, last): return 10
    def held_buttons(self): return self.held
    def emergency_pressed(self): return self.f8
    def grab(self, rect):
        if self.grab_hook: self.grab_hook()
        return Image.new('RGB', (rect[2]-rect[0], rect[3]-rect[1]))
    def move(self, xy):
        self.moves.append(xy)
        self.last += 1
        if self.move_hook: self.move_hook()
    def down(self):
        self.downs += 1
        if self.down_error: raise WindowsInputError('windows_click_uncertain')
    def up(self): self.ups += 1; self.last += 1


class WindowsMouseTests(unittest.TestCase):
    def test_other_account_still_captures_visible_screen_during_rta_priority(self):
        self.coordinator.prioritize('account3',2)
        self.desktop.active=1
        im=self.device.observe_passive()
        self.assertGreater(im.width,0);self.assertEqual((self.desktop.downs,self.desktop.ups),(0,0))
        self.assertEqual(self.desktop.active,1)
        with self.assertRaisesRegex(WindowsInputError,'windows_realtime_yield'):self.device.capture()
    def test_observation_rejects_interior_overlay_missed_by_old_five_probes(self):
        rect=viewport(self.desktop.items[0],self.accounts[0]['window'])
        left,top,right,bottom=rect
        def target(point):
            x,y=point
            return 99 if left+(right-left)*.18<x<left+(right-left)*.42 and top+(bottom-top)*.18<y<top+(bottom-top)*.42 else 1
        self.desktop.target_at=target
        with self.assertRaisesRegex(WindowsInputError,'windows_window_obscured'):
            self.device.observe_passive()
    def test_observation_rejects_overlay_that_appears_during_grab(self):
        self.desktop.grab_hook=lambda:setattr(self.desktop,'blocked',True)
        with self.assertRaisesRegex(WindowsInputError,'windows_window_obscured'):
            self.device.observe_passive()
    def test_scroll_uses_fresh_frame_and_never_mouse_down(self):
        self.desktop.wheel=lambda direction:setattr(self.desktop,'scrolled',direction)
        self.device.capture();self.device.scroll([300,300],1)
        self.assertEqual(self.desktop.scrolled,1)
        self.assertEqual((self.desktop.downs,self.desktop.ups),(0,0))
        with self.assertRaisesRegex(WindowsInputError,'fresh_capture'):self.device.scroll([300,300],1)
        for gate in ('f8','held','focus','obscured','user'):
            self.setUp();self.desktop.wheel=lambda direction:self.fail('blocked scroll sent')
            self.device.capture()
            if gate=='f8':self.desktop.f8=True
            elif gate=='held':self.desktop.held=True
            elif gate=='focus':self.desktop.active=99
            elif gate=='obscured':self.desktop.blocked=True
            else:self.desktop.last+=1
            with self.assertRaises(WindowsInputError):self.device.scroll([300,300],1)
        self.assertEqual((self.desktop.downs,self.desktop.ups),(0,0))

    def setUp(self):
        self.desktop = Desktop()
        self.coordinator = MouseCoordinator()
        self.accounts = [{'id': 'account'+str(i+1), 'window': {
            'process_name': 'MuMuNxDevice.exe',
            'title_regex': '^Android Device'+('-'+str(i) if i else '')+'$',
            'client_insets': [0, 40, 0, 0], 'insets_units': 'physical',
            'aspect_ratio': [16, 9], 'viewport_verified': True}}
            for i in range(3)]
        self.coordinator.accounts = self.accounts
        self.devices = [WindowsMouse(a, {'mode': 'live'}, self.desktop, self.coordinator) for a in self.accounts]
        self.device = self.devices[0]

    def test_completed_close_parks_outside_game_without_another_click(self):
        self.device.capture();self.device.tap([1100,80])
        self.assertTrue(self.device.park_pointer())
        point=self.desktop.moves[-1]
        self.assertLess(point[1],viewport(self.desktop.items[0],self.accounts[0]['window'])[1])
        self.assertEqual((self.desktop.downs,self.desktop.ups),(1,1))
        self.assertFalse(self.device.park_pointer())

    def test_parking_preserves_stop_user_focus_geometry_and_toolbar_guards(self):
        for guard in ('f8','user','focus','geometry','obscured','held','no_toolbar'):
            self.setUp();self.device.capture();self.device.tap([1100,80])
            before=len(self.desktop.moves)
            if guard=='f8':self.desktop.f8=True
            elif guard=='user':self.desktop.last+=1
            elif guard=='focus':self.desktop.active=99
            elif guard=='geometry':self.desktop.items[0]=Window(1,100,'Android Device','MuMuNxDevice.exe',(0,100,1265,852))
            elif guard=='obscured':self.desktop.blocked=True
            elif guard=='held':self.desktop.held=True
            elif guard=='no_toolbar':self.accounts[0]['window']['client_insets']=[0,0,0,0]
            self.assertFalse(self.device.park_pointer(),guard)
            self.assertEqual(len(self.desktop.moves),before,guard)

    def assert_blocked(self, code, change):
        self.device.capture()
        change()
        with self.assertRaisesRegex(WindowsInputError, code): self.device.tap([20, 30])
        self.assertEqual(self.desktop.downs, 0)

    def test_small_taskbar_overlap_does_not_block_game_observation(self):
        self.desktop.items[1] = Window(2, 101, 'Android Device-1', 'MuMuNxDevice.exe',
                                       (31,872,909,1406))
        device = WindowsMouse(self.accounts[1], {'mode':'live'}, self.desktop, self.coordinator)
        self.desktop.target_at = lambda xy: 99 if xy[1]>=1392 else 2
        self.assertEqual(device.observe().size, (878,494))
        self.assertEqual(self.desktop.moves, [])
        device.capture()
        with self.assertRaisesRegex(WindowsInputError, 'windows_window_obscured'):
            device.tap([30,490])
        self.assertEqual(self.desktop.downs,0)

    def test_moving_and_resizing_recomputes_capture_and_click(self):
        from swmanager.vision import action_coordinates
        for width in (630,878,1002,1248,1920):
            height=round(width*9/16)
            for left,top in ((-1000,100),(50,50)):
                with self.subTest(width=width,position=(left,top)):
                    self.desktop.items[0] = Window(1,100,'Android Device','MuMuNxDevice.exe',
                        (left,top,left+width,top+40+height))
                    im=self.device.capture()
                    xy=action_coordinates({'size':[1920,1080], 'auto_scale_resolution':True,
                        'actions':{'button':[960,540]}},'button',im.size)
                    self.device.tap(xy)
                    self.assertEqual(self.desktop.moves[-1],(left+xy[0],top+40+xy[1]))

    def test_observation_does_not_take_focus_or_create_input_frame(self):
        self.desktop.active = 99
        self.desktop.target_at = lambda point: 1
        self.device.observe()
        self.assertEqual(self.desktop.active, 99)
        self.assertEqual(self.desktop.moves, [])
        self.assertIsNone(self.device.frame)

    def test_obscured_live_observation_reveals_bound_window_without_click(self):
        self.desktop.active = 99
        self.device.observe()
        self.assertEqual(self.desktop.active, 1)
        self.assertIsNone(self.device.frame)
        self.assertEqual(self.desktop.downs, 0)
        self.device.capture(); self.device.tap([20, 30])
        self.assertEqual(self.desktop.downs, 1)

    def test_passive_and_nonlive_observation_never_reveal_obscured_window(self):
        self.desktop.active = 99
        with self.assertRaisesRegex(WindowsInputError, 'windows_window_obscured'):
            self.device.observe_passive()
        for mode in ('observe', 'dry_run'):
            self.device.config['mode'] = mode
            with self.assertRaisesRegex(WindowsInputError, 'windows_window_obscured'):
                self.device.observe()
        self.assertEqual(self.desktop.active, 99)

    def test_reveal_respects_emergency_and_held_mouse(self):
        self.desktop.active = 99
        self.desktop.held = True
        with self.assertRaisesRegex(WindowsInputError, 'windows_user_active'):
            self.device.observe()
        self.desktop.held = False
        self.coordinator.emergency.set()
        with self.assertRaisesRegex(WindowsInputError, 'windows_emergency_stop'):
            self.device.observe()
        self.assertEqual(self.desktop.active, 99)
        self.assertIsNone(self.device.frame)

    def test_unremovable_overlay_still_blocks_observation_and_input(self):
        self.desktop.blocked = True
        with self.assertRaisesRegex(WindowsInputError, 'windows_window_obscured'):
            self.device.observe()
        self.assertIsNone(self.device.frame)
        self.assertEqual(self.desktop.downs, 0)

    def test_successful_reveal_does_not_delay_alternating_accounts(self):
        second=WindowsMouse(self.coordinator.accounts[1],self.device.config,self.desktop,self.coordinator)
        for stamp in (100,101,102):
            with patch('swmanager.windows_input.time.monotonic',return_value=stamp):
                self.device.observe()
                second.observe()
                self.device.capture()
                self.device.tap([20,30])
        self.assertEqual(self.desktop.downs,3)
        self.assertEqual(self.device.next_reveal,0)

    def test_failed_reveal_has_short_backoff_and_never_clicks(self):
        self.desktop.blocked=True
        with patch('swmanager.windows_input.time.monotonic',return_value=100):
            with self.assertRaisesRegex(WindowsInputError,'windows_window_obscured'):self.device.observe()
        self.desktop.blocked=False;self.desktop.active=99
        with patch('swmanager.windows_input.time.monotonic',return_value=101):
            with self.assertRaisesRegex(WindowsInputError,'windows_window_obscured'):self.device.observe()
        with patch('swmanager.windows_input.time.monotonic',return_value=102):self.device.observe()
        self.assertEqual(self.desktop.downs,0)

    def test_activity_option_accepts_keyboard_activity_but_not_held_mouse(self):
        self.device.config['allow_user_activity'] = True
        self.desktop.idle_seconds = lambda last: 0
        self.device.capture()
        self.desktop.last += 1
        self.device.tap([20,30])
        self.assertEqual(self.desktop.downs, 1)
        self.desktop.held = True
        with self.assertRaisesRegex(WindowsInputError, 'windows_user_active'):
            self.device.capture()

    def test_each_account_maps_to_its_own_window_and_real_screen_coordinates(self):
        for i, device in enumerate(self.devices):
            image = device.capture()
            self.assertEqual(image.size, (1265, 712))
            device.tap([20, 30])
            self.assertEqual(self.desktop.moves[-1], (-980+i*100, 170))
        self.assertEqual((self.desktop.downs, self.desktop.ups), (3, 3))

    def test_ambiguous_window_never_guesses(self):
        self.desktop.items.append(self.desktop.items[0])
        with self.assertRaisesRegex(WindowsInputError, 'windows_window_ambiguous'): self.device.capture()
        self.assertEqual(self.desktop.moves, [])

    def test_wrong_process_with_matching_title_rejected(self):
        w = self.desktop.items[0]
        self.desktop.items[0] = Window(w.handle, w.pid, w.title, 'other.exe', w.client)
        with self.assertRaisesRegex(WindowsInputError, 'windows_window_missing'): self.device.capture()

    def test_overlapping_account_selectors_rejected(self):
        self.accounts[1]['window']['title_regex'] = '^Android Device$'
        with self.assertRaisesRegex(WindowsInputError, 'windows_account_collision'): self.device.capture()

    def test_missing_window_does_not_fall_back_to_another_account(self):
        self.desktop.items.pop(0)
        with self.assertRaisesRegex(WindowsInputError, 'windows_window_missing'): self.device.capture()
        self.assertEqual(self.desktop.moves, [])

    def test_focus_change_after_capture_blocks_click(self):
        self.assert_blocked('windows_focus_changed', lambda: setattr(self.desktop, 'active', 2))

    def test_window_move_after_capture_blocks_click(self):
        def moved():
            w = self.desktop.items[0]
            self.desktop.items[0] = Window(w.handle, w.pid, w.title, w.process, (-950, 100, 315, 852))
        self.assert_blocked('windows_geometry_changed', moved)

    def test_hwnd_reuse_with_other_pid_blocks_click(self):
        def reused():
            w = self.desktop.items[0]
            self.desktop.items[0] = Window(w.handle, 900, w.title, w.process, w.client)
        self.assert_blocked('windows_geometry_changed', reused)

    def test_new_window_geometry_is_accepted_only_after_new_capture(self):
        w = self.desktop.items[0]
        self.desktop.items[0] = Window(w.handle, w.pid, w.title, w.process, (-950, 100, 315, 852))
        self.device.capture(); self.device.tap([20, 30])
        self.assertEqual(self.desktop.moves[-1], (-930, 170))

    def test_keyboard_or_mouse_activity_after_capture_blocks_click(self):
        self.assert_blocked('windows_user_active', lambda: setattr(self.desktop, 'last', 11))

    def test_held_mouse_button_blocks_click(self):
        self.assert_blocked('windows_user_active', lambda: setattr(self.desktop, 'held', True))

    def test_recent_human_input_blocks_capture(self):
        self.desktop.idle_seconds = lambda last: .1
        with self.assertRaisesRegex(WindowsInputError, 'windows_user_active'): self.device.capture()

    def test_own_mouse_input_does_not_block_next_account(self):
        self.device.capture(); self.device.tap([20, 30])
        self.desktop.idle_seconds = lambda last: .1
        self.devices[1].capture(); self.devices[1].tap([20, 30])
        self.assertEqual(self.desktop.downs, 2)

    def test_overlay_blocks_capture(self):
        self.desktop.blocked = True
        with self.assertRaisesRegex(WindowsInputError, 'windows_window_obscured'): self.device.capture()

    def test_overlay_at_click_point_blocks_click(self):
        self.assert_blocked('windows_window_obscured', lambda: setattr(self.desktop, 'blocked', True))

    def test_focus_failure_does_not_send_click(self):
        self.desktop.focus_error = True
        with self.assertRaisesRegex(WindowsInputError, 'windows_focus_denied'): self.device.capture()
        self.assertEqual(self.desktop.downs, 0)

    def test_f8_emergency_is_latched_across_all_accounts(self):
        self.assert_blocked('windows_emergency_stop', lambda: setattr(self.desktop, 'f8', True))
        self.desktop.f8 = False
        with self.assertRaisesRegex(WindowsInputError, 'windows_emergency_stop'): self.devices[1].capture()

    def test_manager_emergency_blocks_input(self):
        flag = threading.Event()
        self.device.emergency = flag
        self.assert_blocked('windows_emergency_stop', flag.set)

    def test_emergency_still_allows_passive_observation_without_input_frame(self):
        self.device.emergency=threading.Event();self.device.emergency.set()
        self.coordinator.emergency.set()
        image=self.device.observe()
        self.assertIsNotNone(image)
        self.assertIsNone(self.device.frame)
        self.assertEqual(self.desktop.downs,0)
        with self.assertRaisesRegex(WindowsInputError,'windows_emergency_stop'):self.device.capture()

    def test_worker_stop_blocks_input(self):
        flag = threading.Event()
        self.device.stop = flag
        self.assert_blocked('windows_emergency_stop', flag.set)

    def test_move_then_focus_theft_does_not_send_mouse_down(self):
        self.desktop.move_hook = lambda: setattr(self.desktop, 'active', 2)
        self.device.capture()
        with self.assertRaisesRegex(WindowsInputError, 'windows_focus_changed'): self.device.tap([20, 30])
        self.assertEqual(self.desktop.downs, 0)

    def test_uncertain_click_is_released_once_and_never_retried(self):
        self.desktop.down_error = True
        self.device.capture()
        with self.assertRaisesRegex(WindowsInputError, 'windows_click_uncertain'): self.device.tap([20, 30])
        with self.assertRaisesRegex(WindowsInputError, 'windows_fresh_capture_required'): self.device.tap([20, 30])
        self.assertEqual((self.desktop.downs, self.desktop.ups), (1, 1))

    def test_frame_cannot_be_used_twice(self):
        self.device.capture(); self.device.tap([20, 30])
        with self.assertRaisesRegex(WindowsInputError, 'windows_fresh_capture_required'): self.device.tap([20, 30])

    def test_old_frame_rejected(self):
        self.device.capture()
        with patch('swmanager.windows_input.time.monotonic', return_value=time.monotonic()+4):
            with self.assertRaisesRegex(WindowsInputError, 'windows_frame_expired'): self.device.tap([20, 30])
        self.assertEqual(self.desktop.downs, 0)

    def test_observe_and_dry_run_never_send_input(self):
        for mode in ('observe', 'dry_run'):
            self.device.config['mode'] = mode
            self.device.capture()
            with self.assertRaisesRegex(WindowsInputError, 'windows_live_required'): self.device.tap([20, 30])
        self.assertEqual(self.desktop.moves, [])

    def test_unverified_viewport_blocks_live_input(self):
        self.assert_blocked('windows_viewport_unverified',
                            lambda: self.accounts[0]['window'].update(viewport_verified=False))

    def test_out_of_bounds_or_noninteger_coordinates_never_clicked(self):
        for xy in ([-1, 0], [1265, 0], [0, 712], [True, 1], [1.5, 2]):
            self.device.capture()
            with self.assertRaisesRegex(WindowsInputError, 'windows_invalid_coordinate'): self.device.tap(xy)
        self.assertEqual(self.desktop.moves, [])

    def test_partial_offscreen_viewport_blocks_capture(self):
        w = self.desktop.items[0]
        self.desktop.items[0] = Window(w.handle, w.pid, w.title, w.process, (-2000, 100, -735, 852))
        with self.assertRaisesRegex(WindowsInputError, 'windows_viewport_offscreen'): self.device.capture()

    def test_user_activity_during_capture_invalidates_frame(self):
        self.desktop.grab_hook = lambda: setattr(self.desktop, 'last', 11)
        with self.assertRaisesRegex(WindowsInputError, 'windows_user_active'): self.device.capture()
        self.assertIsNone(self.device.frame)

    def test_shared_desktop_transactions_do_not_overlap(self):
        order = []
        entered = threading.Event()
        def first():
            with self.devices[0].transaction():
                order.append('first-enter'); entered.set(); time.sleep(.04); order.append('first-exit')
        def second():
            entered.wait()
            with self.devices[1].transaction(): order.append('second-enter')
        a, b = threading.Thread(target=first), threading.Thread(target=second)
        a.start(); b.start(); a.join(); b.join()
        self.assertEqual(order, ['first-enter', 'first-exit', 'second-enter'])

    def test_legacy_running_check_precedes_any_input(self):
        self.device.config['legacy_manager_lock'] = 'legacy.lock'
        with patch('swmanager.windows_input.ensure_legacy_stopped',
                   side_effect=WindowsInputError('windows_legacy_manager_running')):
            with self.assertRaisesRegex(WindowsInputError, 'windows_legacy_manager_running'): self.device.capture()
        self.assertEqual(self.desktop.moves, [])

    def test_production_selector_is_guarded_before_focus_while_legacy_runs(self):
        self.device.config.update(legacy_manager_lock='legacy.lock', protected_windows=[
            {'process_name': 'MuMuNxDevice.exe', 'title_regex': '^Android Device$'}])
        with patch('swmanager.windows_input.ensure_legacy_stopped',
                   side_effect=WindowsInputError('windows_legacy_manager_running')):
            with self.assertRaisesRegex(WindowsInputError, 'windows_legacy_manager_running'): self.device.capture()
        self.assertEqual(self.desktop.moves, [])

    def test_separate_qa_instance_can_be_tested_without_stopping_production(self):
        w = self.desktop.items[0]
        self.desktop.items[0] = Window(w.handle, w.pid, 'SWM-QA-1', w.process, w.client)
        self.accounts[0]['window']['title_regex'] = '^SWM-QA-1$'
        self.device.config.update(legacy_manager_lock='legacy.lock', protected_windows=[
            {'process_name': 'MuMuNxDevice.exe', 'title_regex': '^Android Device$'},
            {'process_name': 'MuMuNxDevice.exe', 'title_regex': '^Android Device-1$'}])
        with patch('swmanager.windows_input.ensure_legacy_stopped') as guard:
            self.device.capture(); self.device.tap([20, 30])
            guard.assert_not_called()
        self.assertEqual(self.desktop.downs, 1)


class GeometryAndConfigTests(unittest.TestCase):
    def test_physical_and_logical_dpi_offsets(self):
        window = Window(1, 1, '', '', (-1920, 0, 0, 1140), 144)
        logical = viewport(window, {'client_insets': [0, 40, 0, 0], 'insets_units': 'logical'})
        physical = viewport(window, {'client_insets': [0, 40, 0, 0], 'insets_units': 'physical'})
        self.assertEqual(logical, (-1920, 60, 0, 1140))
        self.assertEqual(physical, (-1920, 50, 0, 1130))

    def test_letterboxing_and_minimum_size(self):
        window = Window(1, 1, '', '', (0, 0, 1600, 940))
        self.assertEqual(viewport(window, {'client_insets': [0, 40, 0, 0]}), (0, 40, 1600, 940))
        with self.assertRaisesRegex(WindowsInputError, 'windows_viewport_too_small'):
            viewport(Window(1, 1, '', '', (0, 0, 320, 220)), {})

    def test_invalid_geometry_and_regex_fail_closed(self):
        for bad in ([0, -1, 0, 0], [0, float('nan'), 0, 0], [0, 0]):
            with self.assertRaises(WindowsInputError): viewport(Window(1, 1, '', '', (0, 0, 1600, 940)), {'client_insets': bad})
        with self.assertRaises(WindowsInputError): resolve_window([], {'process_name': 'x.exe', 'title_regex': '['})

    def test_project_defaults_isolate_production_and_prevent_live_input(self):
        cfg = json.loads((Path(__file__).parents[1]/'config.example.json').read_text(encoding='utf-8'))
        self.assertEqual(cfg['input_backend'], 'windows')
        self.assertEqual(cfg['mode'], 'dry_run')
        self.assertNotIn('adb_path', cfg)
        self.assertFalse(cfg['remote_control']['enabled'])
        self.assertFalse(cfg['kakao']['enabled'])
        self.assertEqual(cfg['data_dir'], 'data-windows')
        validate_config(cfg)
        cfg['mode'] = 'live'
        with self.assertRaisesRegex(ValueError, '검수'): validate_config(cfg)

    def test_accounts_1_2_3_live_config_requires_unique_verified_bindings(self):
        cfg = json.loads((Path(__file__).parents[1]/'config.example.json').read_text(encoding='utf-8'))
        cfg['mode'] = 'live'
        for a in cfg['accounts']:
            a['enabled'] = True
            a['window']['viewport_verified'] = True
        self.assertEqual(len(validate_config(cfg)), 3)
        cfg['accounts'][2]['window'] = copy.deepcopy(cfg['accounts'][0]['window'])
        with self.assertRaisesRegex(ValueError, '다른 Windows'): validate_config(cfg)

    def test_adb_backend_cannot_be_selected_in_windows_runtime(self):
        with self.assertRaisesRegex(ValueError, 'windows만'): make_devices([], {'input_backend': 'adb'}, None)

    def test_runtime_factory_uses_one_shared_desktop_and_coordinator(self):
        cfg = json.loads((Path(__file__).parents[1]/'config.example.json').read_text(encoding='utf-8'))
        accounts = cfg['accounts']
        with patch('swmanager.windows_input.WindowsDesktop', return_value=Desktop()), patch('subprocess.run') as adb:
            devices = make_devices(accounts, cfg, threading.Event())
            self.assertEqual(len(devices), 3)
            self.assertIs(devices[0].desktop, devices[2].desktop)
            self.assertIs(devices[0].coordinator, devices[1].coordinator)
            self.assertEqual(devices[0].config['mode'], 'dry_run')
            adb.assert_not_called()


class WorkerWindowsIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SafetyTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.desktop = Desktop()
        self.coordinator = MouseCoordinator()

    def worker(self, number):
        worker, unused, rec = self.fixture.worker('account'+str(number))
        self.desktop.active = number
        worker.account['window'] = {'process_name': 'MuMuNxDevice.exe',
            'title_regex': '^Android Device'+('-'+str(number-1) if number > 1 else '')+'$',
            'client_insets': [0, 40, 0, 0], 'viewport_verified': True}
        worker.device = WindowsMouse(worker.account, {'mode': 'live'}, self.desktop,
                                     self.coordinator, self.fixture.emergency, worker.stop)
        return worker, rec

    def screen(self, worker, rec, state, facts, now):
        from swmanager.vision import Observation
        rec.observation = Observation(state, facts, {'verified': True})
        worker.tick(now); worker.tick(now+.1)

    def test_all_three_accounts_sale_and_restart_through_windows_backend(self):
        for number in (1, 2, 3):
            worker, rec = self.worker(number)
            for state, facts, now in [('finished', {'count': '30', 'total': '30'}, 0),
                                     ('sell_select', {'targets': '1'}, 1),
                                     ('sell_confirm', {'sale_confirmed': True}, 2),
                                     ('sold', {}, 3), ('sell_select', {'targets': '0'}, 3.5),
                                     ('sold', {}, 3.8), ('restart', {'repeat': '30'}, 4),
                                     ('running', {}, 5)]:
                self.screen(worker, rec, state, facts, now)
            self.assertEqual(worker.restarts, 1)
            self.assertFalse(worker.paused.is_set())
            self.assertEqual(worker.store.unresolved(worker.id), [])
        self.assertEqual((self.desktop.downs, self.desktop.ups), (21, 21))

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_account_two_purchase_confirmation_is_not_retried_after_uncertain_mouse_input(self):
        worker, rec = self.worker(2)
        worker.baseline = {'balance': 33226, 'energy': 93}
        self.desktop.down_error = True
        from swmanager.vision import Observation
        rec.observation = Observation('purchase_confirm',
            {'energy': 93, 'product': 'III', 'gain': 300, 'price': 90}, {})
        worker.tick(0)
        with self.assertRaisesRegex(WindowsInputError, 'windows_click_uncertain'): worker.tick(.1)
        worker.pause('windows_click_uncertain')
        self.assertEqual(len(worker.store.unresolved(worker.id)), 1)
        worker.tick(3)
        self.assertEqual(self.desktop.downs, 1)


class NativeAdapterContractTests(unittest.TestCase):
    def test_already_foreground_mumu_is_still_raised_to_top(self):
        from unittest.mock import Mock
        from swmanager.windows_input import WindowsDesktop
        desktop=WindowsDesktop.__new__(WindowsDesktop)
        desktop.user=Mock();desktop.foreground=lambda:1
        desktop.focus(1,.1)
        desktop.user.BringWindowToTop.assert_called_once_with(1)
        desktop.user.SendInput.assert_not_called()
    def test_mumu_renderer_hit_test_uses_root_owner(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        from swmanager.windows_input import WindowsDesktop
        desktop = WindowsDesktop.__new__(WindowsDesktop)
        desktop.user = Mock()
        desktop.user.WindowFromPoint.return_value = 7
        desktop.user.GetAncestor.return_value = 1
        desktop.user.GetForegroundWindow.return_value = 7
        desktop.physical_pixels = nullcontext
        self.assertEqual(desktop.target_at((10, 10)), 1)
        desktop.user.GetAncestor.assert_called_with(7, 3)
        self.assertEqual(desktop.foreground(), 1)

    def test_sendinput_native_structure_has_correct_size_and_flags(self):
        import ctypes
        from unittest.mock import Mock
        from swmanager.windows_input import WindowsDesktop
        desktop = WindowsDesktop.__new__(WindowsDesktop)
        desktop.user = Mock()
        sizes = []
        def send(count, pointer, size):
            event = pointer._obj
            sizes.append(size)
            self.assertEqual(event.type, 0)
            self.assertEqual(event.mouse.dwFlags, 2)
            return 1
        desktop.user.SendInput.side_effect = send
        desktop._send(2)
        self.assertEqual(sizes, [40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28])


if __name__ == '__main__': unittest.main()

class UserControlWaitTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SafetyTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.worker = self.fixture.w

    def test_user_input_wait_is_not_a_stop_notification(self):
        self.assertTrue(self.worker.defer_user_input('windows_user_active'))
        self.assertFalse(self.worker.paused.is_set())
        self.assertEqual(self.fixture.notifier.messages, [])
        self.assertTrue(self.worker.status()['user_wait'])
        self.worker.expected = {'running'}
        self.worker.deadline = 100
        self.worker.user_wait_clock -= 10
        self.worker.extend_user_wait()
        self.assertGreaterEqual(self.worker.deadline, 110)

    def test_unresolved_purchase_is_not_automatically_retried(self):
        self.worker.operation = 'uncertain-purchase'
        self.assertFalse(self.worker.defer_user_input('windows_user_active'))
        self.assertFalse(self.worker.status()['user_wait'])

    def test_transient_focus_failure_retries_without_pausing(self):
        w=self.worker
        calls=[]
        def tick():
            calls.append(1)
            if len(calls)==1:raise WindowsInputError('windows_focus_denied')
            w.stop.set()
        w.tick=tick
        w.run()
        self.assertEqual(len(calls),2)
        self.assertFalse(w.paused.is_set())
        self.assertEqual(self.fixture.notifier.messages,[])

    def test_focus_failure_with_unresolved_operation_still_pauses(self):
        w=self.worker;w.operation='existing-sale'
        def tick():
            w.stop.set()
            raise WindowsInputError('windows_focus_denied')
        w.tick=tick;w.run()
        self.assertTrue(w.paused.is_set())
        self.assertEqual(w.operation,'existing-sale')


class RTAAfterClickTests(unittest.TestCase):
    def test_rta_dismisses_skill_hover_without_a_second_click_or_overriding_user(self):
        from types import SimpleNamespace
        from swmanager.world_arena_runtime import GuardedDispatcher
        from swmanager.world_arena import Action
        for user_moved in (False,True):
            fixture=WindowsMouseTests();fixture.setUp();device=fixture.device;desktop=fixture.desktop
            class Owner:
                w=SimpleNamespace(device=device)
                def tap(self,point):
                    device.tap(point)
                    if user_moved:desktop.last+=1
                    return True
            owner=Owner()
            def capture():
                im=device.capture()
                return {'verified':True,'account':'account1','match_id':'m','stage':'ban','stage_id':'ban',
                        'own_turn':True,'captured_at':time.monotonic(),'size':list(im.size),
                        'confirm_enabled':True,'selected_ban':'enemy:0','controls':{'confirm_ban':[300,100]}}
            facts=capture();dispatcher=GuardedDispatcher(capture,owner.tap,time.monotonic,lambda:False)
            self.assertTrue(dispatcher(Action('confirm_ban',None,'token'),facts))
            self.assertEqual((desktop.downs,desktop.ups),(1,1))
            self.assertEqual(len(desktop.moves),1 if user_moved else 2)
            if not user_moved:
                rect=device.geometry(desktop.items[0]);self.assertEqual(desktop.moves[-1],(rect[0]+(rect[2]-rect[0])//2,rect[3]-10))
