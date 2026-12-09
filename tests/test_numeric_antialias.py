import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer
class NumericAntialiasTests(unittest.TestCase):
    def test_native_failed_frame_all_three_profiles(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/shop-1761-adb-regression.png') as image:
            for n in (1,2,3):
                for size in ((1248,702),(1264,711),(1920,1080)):
                    with self.subTest(account=n,size=size):
                        o=Recognizer(root/f'profiles/account{n}.json').recognize(image.resize(size,Image.Resampling.LANCZOS))
                        self.assertEqual(o.state,'shop')
                        self.assertEqual(o.facts.get('balance'),'1761')

    def test_all_values_below_100000_with_and_without_commas(self):
        from swmanager.numeric import _number,_energy
        for value in range(100000):
            self.assertEqual(_number(str(value)),value)
            self.assertEqual(_number(format(value,',')),value)
            self.assertEqual(_energy(str(value)+'/99999'),value)
            self.assertEqual(_energy(format(value,',')+'/99,999'),value)
        for malformed in ('1,76','1,2,3','-10','1.5','abc','12/13'):
            self.assertIsNone(_number(malformed))

    def test_small_windows_shop_all_profiles(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/windows-shop-small-regression.png') as image:
            for n in (1,2,3):
                with self.subTest(account=n):
                    result=Recognizer(root/f'profiles/account{n}.json').recognize(image)
                    self.assertEqual(result.state,'shop')
                    self.assertEqual(result.facts.get('balance'),'1761')
                    self.assertEqual(result.facts.get('energy'),'7')

    def test_small_windows_restart_all_profiles(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/windows-restart-small-regression.png') as image:
            for n in (1,2,3):
                with self.subTest(account=n):
                    result=Recognizer(root/f'profiles/account{n}.json').recognize(image)
                    self.assertEqual(result.state,'restart')

    def test_hovered_sale_cancel_all_profiles(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/windows-select-small-regression.png') as image:
            for n in (1,2,3):
                with self.subTest(account=n):
                    result=Recognizer(root/f'profiles/account{n}.json').recognize(image)
                    self.assertEqual(result.state,'sell_select')
                    self.assertEqual(result.facts.get('targets'),'1')

    def test_balance_edge_loss_all_profiles_and_sizes(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/windows-shop-balance-antialias-regression.png') as image:
            for n in (1,2,3):
                recognizer=Recognizer(root/f'profiles/account{n}.json')
                for size in ((1002,564),(878,494),(1248,702),(1920,1080)):
                    with self.subTest(account=n,size=size):
                        result=recognizer.recognize(image.resize(size,Image.Resampling.LANCZOS))
                        self.assertEqual(result.state,'shop')
                        self.assertEqual(result.facts.get('balance'),'1246')

    def test_fallback_conflicting_masks_remain_unknown(self):
        from unittest.mock import patch
        from swmanager.numeric import read_number
        with patch('swmanager.numeric._read_text', side_effect=lambda image,bank,fraction,**kwargs: '1234' if fraction<.7 else '1235'):
            # The strict first read must be missing to enter consensus recovery.
            with patch('swmanager.numeric._number', side_effect=[None]+[1234]*4+[1235]*5):
                self.assertIsNone(read_number(None,{}))

    def test_running_resize_anchor_shift_all_profiles(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/windows-resize-running-regression.png') as image:
            for n in (1,2,3):
                r=Recognizer(root/f'profiles/account{n}.json')
                for size in ((1009,567),(878,494),(1002,564),(1248,702)):
                    with self.subTest(account=n,size=size):
                        self.assertEqual(r.recognize(image.resize(size,Image.Resampling.LANCZOS)).state,'running')

    def test_finished_resize_all_profiles(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/windows-resize-finished-regression.png') as image:
            for n in (1,2,3):
                r=Recognizer(root/f'profiles/account{n}.json')
                for size in ((1009,567),(878,494),(1002,564),(1248,702)):
                    with self.subTest(account=n,size=size):
                        self.assertEqual(r.recognize(image.resize(size,Image.Resampling.LANCZOS)).state,'finished')

    def test_resized_sale_selection_all_profiles(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/windows-resize-sell-select-regression.png') as image:
            for n in (1,2,3):
                r=Recognizer(root/f'profiles/account{n}.json')
                for size in ((1009,567),(878,494),(1002,564),(1248,702)):
                    with self.subTest(account=n,size=size):
                        o=r.recognize(image.resize(size,Image.Resampling.LANCZOS))
                        self.assertEqual(o.state,'sell_select')
                        self.assertEqual(o.facts.get('targets'),'1')

    def test_resized_restart_all_profiles(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/windows-resize-restart-regression.png') as image:
            for n in (1,2,3):
                r=Recognizer(root/f'profiles/account{n}.json')
                for size in ((1009,567),(878,494),(1002,564),(1248,702)):
                    with self.subTest(account=n,size=size):
                        o=r.recognize(image.resize(size,Image.Resampling.LANCZOS))
                        self.assertEqual(o.state,'restart')
                        self.assertEqual(o.facts.get('repeat'),'30')
