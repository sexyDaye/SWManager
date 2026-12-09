import unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
from swmanager.vision import Recognizer
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]

class RaidWarningPointerTests(unittest.TestCase):
    def test_actual_pointer_variants_and_scales(self):
        for account in (1,2):
            r=Recognizer(ROOT/f'profiles/account{account}.json')
            for source in ('raid-20261022/sale-after-confirm.png','raid-warning-20261022/actual.png'):
                im=Image.open(ROOT/'qa-native'/source).convert('RGB')
                for size in (im.size,(1000,562),(1280,720),(1920,1080)):
                    o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                    self.assertEqual(o.state,'sale_warning',(account,source,size))
                    self.assertTrue(o.facts['warning_confirmed'])

    def test_confirmations_park_pointer_and_warning_does_not_repeat(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.adb.park_pointer=Mock(return_value=True)
        f.rec.profile['actions']['confirm_sale_warning']=[14,20]
        f.screen('finished',{'energy':'500'},0)
        f.screen('sell_select',{'targets':'1'},1)
        f.adb.park_pointer.reset_mock()
        f.screen('sell_confirm',{'sale_confirmed':True},2)
        f.adb.park_pointer.assert_called_once()
        oid=f.w.operation
        f.adb.park_pointer.reset_mock()
        f.screen('sale_warning',{'warning_confirmed':True,'raid_warning':True},3)
        f.adb.park_pointer.assert_called_once()
        taps=len(f.adb.taps);f.screen('sale_warning',{'warning_confirmed':True,'raid_warning':True},3.5)
        self.assertEqual(len(f.adb.taps),taps);self.assertEqual(f.w.operation,oid)
