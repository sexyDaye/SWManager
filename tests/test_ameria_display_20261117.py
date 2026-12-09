"""Native 41/158/0, unreadable visibility, persisted display-only telemetry."""
import time,unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from unittest.mock import patch
from PIL import Image
from swmanager.ameria import read_display_remaining,read_remaining
from swmanager.vision import Recognizer,Observation
from swmanager.reports import resource_chips,format_report
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'qa-native/ameria-display-20261117'

class NativeDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readers=[Recognizer(ROOT/f'profiles/account{n}.json') for n in (1,2,3)]

    def test_all_profiles_native_and_resized_include_158_and_zero(self):
        for r in self.readers:
            for n,value in ((1,41),(2,158),(3,0)):
                with Image.open(QA/f'before-account{n}.png') as raw:
                    for size in ((1920,1080),(1280,720),(1000,562)):
                        im=raw.convert('RGB').resize(size,Image.Resampling.LANCZOS)
                        self.assertEqual(read_display_remaining(im,r.energy_bank,ROOT/'profiles'),value,(r.path,n,size))

    def test_missing_icon_or_digits_does_not_infer_zero(self):
        with Image.open(QA/'before-account2.png') as raw:base=raw.convert('RGB')
        for box in ((1534,62,1587,86),(1534,15,1587,60)):
            damaged=base.copy();damaged.paste((20,20,20),box)
            for r in self.readers:
                self.assertIsNone(read_display_remaining(damaged,r.energy_bank,ROOT/'profiles'))

    def test_authorization_reader_does_not_load_display_only_glyphs(self):
        from swmanager import ameria
        with Image.open(QA/'before-account2.png') as raw:im=raw.convert('RGB')
        original=ameria._digit_samples
        with patch.object(ameria,'_digit_samples',wraps=original) as read:
            read_remaining(im,self.readers[0].energy_bank,ROOT/'profiles')
        self.assertTrue(read.called)
        self.assertFalse(any('ameria_display_digits' in call.args for call in read.call_args_list))

    def test_village_snapshot_survives_restart_without_authorizing_refill(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        for n,r in enumerate(self.readers,1):
            w,_,_=f.worker('account'+str(n))
            with Image.open(QA/f'before-account{n}.png') as raw:w.last_image=raw.convert('RGB')
            w.rec.path=r.path;w.rec.energy_bank=r.energy_bank;w.last_seen=time.time()
            w.record_ameria_snapshot(Observation('dungeon_home',{},{}))
            expected={1:41,2:158,3:0}[n]
            self.assertEqual(w.status()['ameria_remaining'],expected)
            self.assertFalse(w.ameria_authorized());self.assertFalse(w.store.flag(w.id,'ameria_snapshot'))
            restored,_,_=f.worker(w.id)
            self.assertEqual(restored.status()['ameria_remaining'],expected)
            self.assertEqual(restored.status()['ameria_updated'],w.last_seen)
            self.assertFalse(restored.ameria_authorized())

class VisibleStatus(unittest.TestCase):
    def status(self,n,**extra):
        return dict(id='account'+str(n),name=('다에','옥절','희옥')[n-1],state='dungeon_home',last_seen=time.time(),**extra)

    def test_report_shows_unknown_for_every_account_instead_of_omitting_ameria(self):
        for n in (1,2,3):
            s=self.status(n)
            self.assertIn('아메리아 미확인',format_report([s]))
            self.assertEqual([c for c in resource_chips(s) if c[0]=='ameria'][0][2],'확인 전')

    def test_today_158_zero_and_yesterday_are_distinct(self):
        now=datetime.now(ZoneInfo('Asia/Seoul'))
        for n in (1,2,3):
            for value in (158,0):
                s=self.status(n,ameria_remaining=value,ameria_updated=now.timestamp())
                self.assertIn('아메리아 '+str(value),format_report([s],now))
                s['ameria_updated']=now.timestamp()-86400
                report=format_report([s],now)
                self.assertIn('아메리아 미확인',report)
                self.assertNotIn('아메리아 '+str(value),report)

if __name__=='__main__':unittest.main()
