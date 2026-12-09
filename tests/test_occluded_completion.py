import unittest
from pathlib import Path
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer,Observation
import test_safety as fixture
ROOT=Path(__file__).resolve().parents[1]
class OccludedCompletion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.r=Recognizer(ROOT/'profiles/account1.json')
    def test_clear_finished_screen_and_missing_anchor(self):
        raw=Image.open(ROOT/'qa-native/kakao-cover-20261026/uncovered.png').convert('RGB')
        for width in (1000,1250,1920):
            self.assertEqual(self.r.recognize(raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS)).state,'finished')
        for key in ('complete30_title','complete30_message','complete30_again'):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);ImageDraw.Draw(im).rectangle(self.r.navigation.specs[key]['roi'],fill='black')
            self.assertNotEqual(self.r.navigation.facts(im).get('result_verified'),True)
    def fixture(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w;c=w.dimension_cycle
        c.task={'enabled':False,'phase':'exited','automatic':True,'regions':['inferath'],'index':0,'completed':{'inferath':30}}
        o=Observation('dimension_finished',{'region':'inferath','stage':5,'complete_verified':True,'count':30},{})
        return f,w,c,o
    def test_owned_completed_automatic_exit_restores_settlement_only(self):
        f,w,c,o=self.fixture();c.tick(o,20)
        self.assertTrue(c.exiting);self.assertFalse(c.task['sale_verified'])
        self.assertEqual(c.task['exit_reason'],'completed_exit_recovery')
        self.assertEqual(f.adb.taps,[]);self.assertEqual(f.store.unresolved(w.id),[])
    def test_manual_pause_pending_operation_or_wrong_batch_never_recovers(self):
        for kind in ('manual','operation','partial','region','nonautomatic'):
            f,w,c,o=self.fixture()
            if kind=='manual':w.store.flag(w.id,'manual_pause',True)
            if kind=='operation':w.operation='existing-sale'
            if kind=='partial':o.facts['count']=29
            if kind=='region':o.facts['region']='karzhan'
            if kind=='nonautomatic':c.task['automatic']=False
            c.tick(o,20);self.assertFalse(c.active,kind);self.assertEqual(f.adb.taps,[])
