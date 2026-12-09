"""2026-12-01: the December attendance popup ('행복한 12월! 연말 특별 출석 이벤트')
held all three logins because the rule required the November title glyphs."""
import itertools,tempfile,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
from swmanager.dungeons import Navigation
from swmanager.startup import StartupVision
from swmanager.startup_login import run
from swmanager.mumu_launcher import LaunchError

ROOT=Path(__file__).resolve().parents[1]
FRAME=ROOT/'qa-native/attendance-december-20261201/frames/attendance-december-user-1920.png'

class DecemberAttendance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nav=Navigation(ROOT/'profiles')   # shared by account1/2/3 (vision.py)
        cls.frame=Image.open(FRAME).convert('RGB')

    def test_recognized_at_device_resolutions_with_close_only(self):
        for size in ((1920,1080),(1600,900),(1280,720),(1000,562)):
            with self.subTest(size=size):
                facts=self.nav.facts(self.frame.resize(size,Image.Resampling.LANCZOS),promotion_only=True)
                self.assertEqual(facts.get('overlay'),'daily_attendance')
                self.assertTrue(facts['close_verified'])
                x,y=facts['close_xy'];self.assertTrue(885<=x<=915 and 20<=y<=50,facts)
                self.assertEqual(self.nav.facts(self.frame.resize(size)).get('state'),'dungeon_promotion')

    def blank(self,box):
        im=self.frame.resize((1000,562),Image.Resampling.LANCZOS)
        ImageDraw.Draw(im).rectangle(box,fill=(25,25,45));return im

    def test_each_required_anchor_is_needed(self):
        for name,box in (('double_text',(730,140,860,190)),('pass_label',(750,98,830,128)),('close',(880,14,922,56))):
            with self.subTest(anchor=name):
                self.assertNotEqual(self.nav.facts(self.blank(box),promotion_only=True).get('overlay'),'daily_attendance')

class LoginClosesAttendance(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        nav=Navigation(ROOT/'profiles');self.home=Image.new('RGB',(1920,1080),'red')
        self.frames=[Image.open(FRAME).convert('RGB'),self.home];self.index=0;self.taps=[]
        self.transport=SimpleNamespace(connect=lambda:None,capture=lambda:self.frames[self.index],tap=self.tap)
        self.stop=SimpleNamespace(wait=lambda seconds:False)
        self.cfg={'data_dir':self.temp.name}
        facts=lambda image:{'state':'dungeon_home','menu':'basic'} if image is self.home else nav.facts(image)
        self.workers=[SimpleNamespace(id=f'account{i}',account={'id':f'account{i}'},control=threading.RLock(),history=[],
                      daily_startup={'run_id':'test'},rec=SimpleNamespace(startup=StartupVision(ROOT/'profiles'),
                      navigation=SimpleNamespace(facts=facts))) for i in (1,2,3)]

    def tap(self,xy):self.taps.append(xy);self.index+=1

    def test_all_three_accounts_close_it_with_one_x_touch(self):
        for w in self.workers:
            with self.subTest(account=w.id):
                self.index=0;self.taps=[]
                counter=itertools.count()
                with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
                    run(w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport)
                self.assertEqual(len(self.taps),1)
                x,y=self.taps[0];self.assertTrue(1700<=x<=1760 and 40<=y<=95,self.taps)
                self.assertEqual(w.state,'dungeon_home')
                self.assertTrue((Path(self.temp.name)/f'startup-login-evidence/{w.id}/test/login_close_promotion-1.png').exists())

    def test_unrecognized_login_screen_is_saved_without_input(self):
        w=self.workers[0];w.rec.navigation.facts=lambda image:{}
        self.frames=[Image.new('RGB',(1920,1080),(40,40,40))]
        counter=itertools.count(step=5)
        with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
            with self.assertRaises(LaunchError):run(w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport,timeout=900)
        self.assertEqual(self.taps,[])
        saved=sorted((Path(self.temp.name)/'startup-login-evidence/account1/test').glob('unrecognized-*.png'))
        self.assertTrue(1<=len(saved)<=5,saved)

if __name__=='__main__':unittest.main()
