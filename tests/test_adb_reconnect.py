import io
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock
from PIL import Image
import test_safety as fixtures
from swmanager.adb import ADB, ADBConnectionError
from swmanager.vision import Observation


class ADBReconnectTests(unittest.TestCase):
    def test_port_change_uses_same_vm_config_before_any_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'vm_config.json'
            path.write_text(json.dumps({'vm': {'nat': {'port_forward': {'adb': {'host_port': '16417'}}}}}))
            adb = ADB('adb.exe', '127.0.0.1:16416', vm_config=str(path))
            data = io.BytesIO(); Image.new('RGB', (32, 32)).save(data, format='PNG')
            adb.command = Mock(side_effect=[b'connected', b'device\n', data.getvalue()])
            self.assertEqual(adb.capture().size, (32, 32))
            self.assertEqual(adb.serial, '127.0.0.1:16417')
            self.assertEqual(adb.command.call_args_list[0].args, ('connect', '127.0.0.1:16417'))

    def test_capture_reconnects_only_selected_instance_then_reads_again(self):
        data = io.BytesIO()
        Image.new('RGB', (32, 32)).save(data, format='PNG')
        adb = ADB('adb.exe', '127.0.0.1:16416')
        adb.command = Mock(side_effect=[RuntimeError('offline'), b'connected', b'device\n', data.getvalue()])
        self.assertEqual(adb.capture().size, (32, 32))
        self.assertEqual([c.args for c in adb.command.call_args_list],
                         [('exec-out', 'screencap', '-p'), ('connect', '127.0.0.1:16416'),
                          ('get-state',), ('exec-out', 'screencap', '-p')])
        self.assertFalse(adb.command.call_args_list[1].kwargs['device'])

    def test_failed_reconnect_has_specific_connection_error(self):
        adb = ADB('adb.exe', '127.0.0.1:16416')
        adb.command = Mock(side_effect=[RuntimeError('offline'), b'failed to connect', RuntimeError('offline'),
                                        b'disconnected', b'failed to connect', RuntimeError('offline')])
        with self.assertRaises(ADBConnectionError): adb.capture()

    def test_stale_offline_transport_is_dropped_for_this_serial_only(self):
        # 2026-12-10 08:31 account1: 'adb connect' kept the 'offline' transport; disconnect + connect fixed it.
        data = io.BytesIO(); Image.new('RGB', (32, 32)).save(data, format='PNG')
        adb = ADB('adb.exe', '127.0.0.1:16384')
        adb.command = Mock(side_effect=[RuntimeError('offline'), b'already connected', RuntimeError('offline'),
                                        b'disconnected', b'connected', b'device', data.getvalue()])
        self.assertEqual(adb.capture().size, (32, 32))
        calls = [c.args for c in adb.command.call_args_list]
        self.assertEqual(calls[3], ('disconnect', '127.0.0.1:16384'))
        self.assertNotIn(('kill-server',), calls)

    def test_tap_is_never_retried_even_when_connection_fails(self):
        adb = ADB('adb.exe', '127.0.0.1:16416')
        adb.command = Mock(side_effect=RuntimeError('offline'))
        with self.assertRaises(ValueError): adb.tap([100, 200])
        adb.command.assert_not_called()

    def test_does_not_guess_other_devices_or_connect_remote_hosts(self):
        adb = ADB('adb.exe', 'other-device')
        adb.command = Mock()
        with self.assertRaises(ADBConnectionError): adb.reconnect()
        adb.command.assert_not_called()


class WorkerConnectionRecoveryTests(unittest.TestCase):
    setUp = fixtures.SafetyTests.setUp
    worker = fixtures.SafetyTests.worker

    def test_disconnected_account_checks_once_a_minute_then_resumes_normal_screen(self):
        self.w.pause('adb_disconnected')
        self.w.next_recovery_check = 0
        capture = self.adb.capture
        self.adb.capture = Mock(side_effect=ADBConnectionError('adb_disconnected'))
        self.w.check_recovery(100)
        self.assertEqual(self.w.next_recovery_check, 160)
        self.w.check_recovery(159)
        self.adb.capture.assert_called_once()
        self.adb.capture = capture
        self.rec.observation = Observation('running', {'energy': 300}, {})
        self.w.check_recovery(160); self.w.check_recovery(162)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.adb.taps, [])

    def test_reconnected_other_menu_is_preserved_and_still_waits(self):
        self.w.pause('adb_disconnected'); self.w.next_recovery_check = 0
        self.rec.observation = Observation('unknown', {}, {})
        self.w.check_recovery(100)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.adb.taps, [])

    def test_uncertain_purchase_remains_blocked_after_device_returns(self):
        operation = self.store.begin('a1', 'purchase', self.w.period(), 90, 2, 180)
        self.store.finish(operation, 'uncertain')
        self.w.pause('adb_disconnected'); self.w.next_recovery_check = 0
        self.rec.observation = Observation('running', {'energy': 300}, {})
        self.w.check_recovery(100); self.w.check_recovery(102)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.adb.taps, [])
