"""2026-12-04 12:20 옥절: the 11:26 storage-maintenance run removed the live manager's still-empty
data-runtime/screens/<run> folder; the Arena 'wings unread' diagnostic save then raised FileNotFoundError and
paused the account (worker_error) for 70 minutes. Diagnostics now recreate the folder and never raise, and the
maintenance removes only empty folders idle past retention (all accounts; design 05/32 2026-12-04).
No real input or real runtime folder: temp folders and the test_safety fake device."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/claude'))


class DiagnosticSave(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.last_image = Image.new('RGB', (8, 8))

    def test_missing_run_folder_is_recreated(self):
        shutil.rmtree(self.w.run_dir, ignore_errors=True)
        path = self.w.save_diagnostic('arena-wings-unread.png')
        self.assertTrue(path and Path(path).exists())

    def test_unwritable_target_returns_none(self):
        with patch.object(Image.Image, 'save', side_effect=OSError('disk')):
            self.assertIsNone(self.w.save_diagnostic('x.png'))

    def test_pause_still_pauses_without_the_folder(self):
        shutil.rmtree(self.w.run_dir, ignore_errors=True)
        self.w.pause('unit_test_reason')
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.w.reason, 'unit_test_reason')


class MaintenanceKeepsFreshEmptyFolders(unittest.TestCase):
    def test_fresh_empty_folder_survives_old_one_goes(self):
        import storage_maintenance as sm
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        screens = tmp / 'data-runtime/screens'
        fresh, old = screens / 'fresh', screens / 'old'
        fresh.mkdir(parents=True); old.mkdir(parents=True)
        t = time.time() - 8 * 86400
        os.utime(old, (t, t))
        with patch.object(sm, 'ROOT', tmp), patch.object(sm, 'TARGETS', ['data-runtime/screens']), \
                patch.object(sm, 'STATE', tmp / 'state.json'), patch.object(sm, 'keep_tokens', return_value=set()):
            sm.run(dry=False)
        self.assertTrue(fresh.exists())
        self.assertFalse(old.exists())


if __name__ == '__main__':
    unittest.main()
