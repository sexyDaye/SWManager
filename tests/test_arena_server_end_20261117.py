import time,unittest
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import test_safety as fixture
from swmanager.vision import Recognizer,Observation

ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'qa-native/arena-server-end-20261117'

class StableMessage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.readers=[Recognizer(ROOT/f'profiles/account{n}.json') for n in (1,2,3)]

    def images(self):
        with Image.open(QA/'account2-notice-native.png') as raw:yield raw.convert('RGB')
        with Image.open(QA/'user-notice.png') as raw:yield raw.convert('RGB').crop((1,40,1407,831))

    def test_current_native_and_user_notice_all_profiles_and_resolutions(self):
        for r in self.readers:
            for raw in self.images():
                for size in ((1000,562),(1280,720),(1920,1080)):
                    o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
                    self.assertEqual(o.state,'arena_server_notice',(r.path,size))
                    self.assertEqual(o.facts['arena_xy'],[500,415])
                    self.assertFalse(o.facts.get('settlement_notice'))

    def test_season_number_and_title_are_not_recognition_requirements(self):
        im=next(self.images()).resize((1000,562),Image.Resampling.LANCZOS)
        font=ImageFont.truetype('C:/Windows/Fonts/malgunbd.ttf',20)
        for season in (1,40,42,99,100,None):
            varied=im.copy();draw=ImageDraw.Draw(varied);draw.rectangle((280,82,720,145),fill=(20,20,20))
            if season is not None:draw.text((365,100),f'아레나 서버대전 시즌 {season} 종료',font=font,fill=(240,210,100))
            for r in self.readers:self.assertEqual(r.recognize(varied).state,'arena_server_notice',season)

    def test_each_fixed_message_line_is_required(self):
        im=next(self.images()).resize((1000,562),Image.Resampling.LANCZOS)
        for anchor in self.readers[0].arena.rules['arena_server_notice_ended_text']['anchors']:
            missing=im.copy();ImageDraw.Draw(missing).rectangle(anchor['roi'],fill=(15,15,15))
            for r in self.readers:self.assertNotEqual(r.recognize(missing).state,'arena_server_notice',anchor['file'])

class EndNoticeControls(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def worker(self,n):
        w,adb,rec=self.f.worker('account'+str(n));rec.profile['size']=[32,32]
        w.streak=2;w.cfg['arena_rivals_enabled']=True
        o=Observation('arena_server_notice',{'arena_action':'arena_server_notice_close','arena_xy':[500,415]}, {})
        rec.observation=o
        return w,adb,rec,o

    def test_normal_arena_closes_without_spending_wing_or_changing_route(self):
        for n in (1,2,3):
            w,adb,_,o=self.worker(n);a=w.arena_cycle;a.set_phase('drain')
            a.tick(o,100)
            self.assertEqual(w.last_action,'arena_server_notice_close');self.assertEqual(a.phase,'drain')
            self.assertFalse(a.pending_start);self.assertEqual(len(adb.taps),1)
            self.assertFalse(w.store.unresolved(w.id))

    def test_world_boss_activity_can_close_notice_and_keep_destination(self):
        for n in (1,2,3):
            w,adb,_,o=self.worker(n)
            w.activity.request('boss','world_boss',lambda *a:None);w.streak=2
            self.assertTrue(w.activity.tick(o,100))
            self.assertEqual(w.activity.task['goal'],'world_boss');self.assertTrue(w.activity.active)
            self.assertFalse(w.world_boss.active);self.assertEqual(len(adb.taps),1)

    def test_dimension_arena_closes_notice_without_starting_match(self):
        for n in (1,2,3):
            w,adb,_,o=self.worker(n);d=w.dimension_arena
            d.task={'enabled':True,'phase':'enter','started':time.time(),'progress_at':time.time()}
            self.assertTrue(d.tick(o,100));self.assertEqual(len(adb.taps),1)
            self.assertEqual(d.task['phase'],'enter');self.assertFalse(d.task.get('in_battle'))

    def test_changed_fresh_frame_emergency_and_purchase_keep_guards(self):
        for kind in ('changed','emergency','purchase'):
            w,adb,rec,o=self.worker(kind);w.arena_cycle.set_phase('drain')
            if kind=='changed':rec.observation=Observation('arena_lobby',{}, {})
            elif kind=='emergency':w.emergency.set()
            else:w.operation=w.store.begin(w.id,'sale','proof')
            w.arena_cycle.tick(o,100);self.assertEqual(adb.taps,[])
            w.emergency.clear()

if __name__=='__main__':unittest.main()
