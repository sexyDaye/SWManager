import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from swmanager.vision import Recognizer
ROOT=Path(__file__).resolve().parents[1]
class TwoDigitWings(unittest.TestCase):
    def test_actual_ten_wings_never_becomes_zero_for_any_account_or_resolution(self):
        for account in ('account1','account2','account3'):
            r=Recognizer(ROOT/f'profiles/{account}.json');r.darena.enabled=True
            for source in ('account1','account2','account3'):
                im=Image.open(ROOT/f'qa-native/darena-zero-return-20261116/{source}-ten.png').convert('RGB')
                for size in ((1000,562),(1280,720),(1920,1080)):
                    with self.subTest(account=account,source=source,size=size):
                        o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                        self.assertEqual(o.state,'darena_lobby');self.assertEqual(o.facts['darena_wings'],10)
    def test_unread_conflicting_or_out_of_range_counters_never_become_zero(self):
        r=Recognizer(ROOT/'profiles/account3.json')
        im=Image.open(ROOT/'qa-native/darena-zero-return-20261116/account3-ten.png')
        for readings in ([None]*4,['31/30']*4,['10/30']*4+['0/30']*4,['1/30','0/30','1/30','0/30']):
            with patch('swmanager.numeric._read_text',side_effect=readings):
                self.assertIsNone(r.darena.wings(im,r.arena.bank))
