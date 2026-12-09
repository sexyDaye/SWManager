"""The full GUI manager keeps convenience features on independent device input."""
import copy,json,tempfile,threading,time,unittest
import logging
from pathlib import Path
from unittest.mock import Mock,patch
from swmanager.app import Manager,load_config
from swmanager.adb import ADBConnectionError
from swmanager.windows_input import WindowsInputError
from rta_local.backend import ManagerDevice
from rta_local.policy import LocalController
from rta_local.runner import PolicyAdapter

ROOT=Path(__file__).resolve().parents[1]

class FullManagerParity(unittest.TestCase):
    def test_full_manager_binds_both_existing_workers_without_constructing_windows_mouse(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg=load_config(ROOT/'manager-config.json');cfg['data_dir']=directory
            cfg['remote_control']={'enabled':False};cfg['kakao']={'enabled':False};cfg['channel_notifications']={'enabled':False}
            with patch('swmanager.app.make_devices',side_effect=AssertionError('Desktop mouse backend used')):
                manager=Manager(cfg)
            try:
                self.assertEqual([w.id for w in manager.workers],[a['id'] for a in cfg['accounts'] if a.get('enabled',True)])   # account3 enabled 2026-11-10
                locks=[]
                for worker in manager.workers:
                    self.assertIsInstance(worker.device,ManagerDevice);self.assertFalse(worker.device.connected)
                    self.assertIsInstance(worker.world_cycle.runtime.controller,LocalController)
                    self.assertIsInstance(worker.world_cycle.adapter,PolicyAdapter)
                    self.assertEqual(worker.world_cycle.runtime.controller.planner.target_policy,'debuff_hp')
                    for convenience in ['arena_cycle','tower_cycle','activity','dimension_cycle','exploration_cycle','daily_cycle']:
                        self.assertIsNotNone(getattr(worker,convenience))
                    locks.append(worker.device.transaction_lock)
                self.assertIsNot(locks[0],locks[1])
            finally:
                manager.close()
                for worker in manager.workers:worker.world_cycle.journal.db.close()
                manager.store.db.close()
                for handler in list(logging.getLogger().handlers):
                    if getattr(handler,'baseFilename',None)==str(Path(directory)/'runtime.log'):
                        logging.getLogger().removeHandler(handler);handler.close()

    def device(self,directory):
        config=ROOT/'rta-config.json';raw=json.loads(config.read_text(encoding='utf8'));account=raw['accounts'][0]
        device=ManagerDevice(account,{'mode':'live','data_dir':directory,'adb_executable':raw['adb_executable']},threading.Event())
        device.desktop.emergency_pressed=Mock(return_value=False)
        return device

    def test_full_manager_dismiss_input_consumes_one_verified_frame(self):
        with tempfile.TemporaryDirectory() as directory:
            device=self.device(directory);device.last_size=(1920,1080);device.last_capture_at=time.monotonic()
            device.frame={'at':device.last_capture_at,'size':device.last_size};device.command=Mock(return_value=b'')
            device.tap((500,250));self.assertIsNone(device.frame)
            with self.assertRaisesRegex(WindowsInputError,'fresh_capture'):device.tap((500,250))
            self.assertEqual(device.command.call_count,1)

    def test_full_manager_connection_fault_uses_existing_auto_recovery_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            device=self.device(directory);device.connected=True
            with patch('rta_local.device.MuMuDevice.capture',side_effect=RuntimeError('not a device fault')):
                with self.assertRaises(RuntimeError):device.capture()
            with patch('rta_local.device.MuMuDevice.capture',side_effect=__import__('rta_local.device',fromlist=['DeviceError']).DeviceError('offline')):
                with self.assertRaisesRegex(ADBConnectionError,'adb_disconnected'):device.capture()
            self.assertFalse(device.connected)

    def test_gui_stop_marker_blocks_touch_even_when_f8_has_been_released(self):
        with tempfile.TemporaryDirectory() as directory:
            device=self.device(directory);(Path(directory)/'STOP').write_text('F8')
            with self.assertRaisesRegex(WindowsInputError,'emergency_stop'):device.check_stop()
            self.assertTrue(device.emergency.is_set())

if __name__=='__main__':unittest.main()
