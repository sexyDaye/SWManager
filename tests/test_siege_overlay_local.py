"""New user screenshot: siege result dismissal is one input, not dungeon settlement."""
import time,unittest
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from unittest.mock import Mock
import test_safety as fixture
from swmanager.vision import Recognizer,Observation
from swmanager.siege_overlay import handle

ROOT=Path(__file__).resolve().parents[1]

class UserSiegeReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image=Image.open(ROOT/'evidence/siege-20261103/game-defeat.png').convert('RGB')
        cls.rec=Recognizer(ROOT/'profiles/account1.json')
    def test_actual_user_defeat_at_multiple_device_resolutions(self):
        for width in [800,1000,1280,1920]:
            image=self.image.resize((width,round(width*.562)),Image.Resampling.LANCZOS)
            facts=self.rec.navigation.facts(image,promotion_only=True)
            self.assertEqual(facts.get('overlay'),'siege_result',width)
            self.assertTrue(facts['close_verified'])
    def test_synthetic_victory_words_and_changed_reward_numbers_use_fixed_labels(self):
        image=self.image.resize((1000,562),Image.Resampling.LANCZOS);draw=ImageDraw.Draw(image)
        font=ImageFont.truetype('C:/Windows/Fonts/malgunbd.ttf',20)
        draw.rectangle((250,215,740,277),fill='black');draw.text((410,225),'VICTORY',fill='yellow',font=font)
        draw.rectangle((474,282,523,308),fill=(25,20,15));draw.text((474,282),'승리',font=font,fill='white')
        for box in [(485,365,578,391),(450,432,499,456),(632,432,682,456)]:draw.rectangle(box,fill='black')
        self.assertEqual(self.rec.navigation.facts(image,promotion_only=True).get('overlay'),'siege_result')
    def test_each_independent_anchor_is_required(self):
        for key in ['siege_result_prefix_v20261103','siege_result_suffix_v20261103',
                    'siege_result_guild_label_v20261103','siege_result_crystal_label_v20261103']:
            image=self.image.resize((1000,562));ImageDraw.Draw(image).rectangle(self.rec.navigation.specs[key]['roi'],fill='black')
            self.assertNotEqual(self.rec.navigation.facts(image,promotion_only=True).get('overlay'),'siege_result',key)
    def worker(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.rec.navigation=Mock();w.rec.navigation.facts.return_value={'overlay':'siege_result','close_verified':True,'close_xy':[500,245]}
        w.device.capture=Mock(return_value=self.image.resize((1000,562)))
        w.expected={'finished_no_sale'};w.deadline=20;w.last_action='cancel_sell';w.progress={'count':14,'total':30}
        return f,w
    def test_one_touch_then_waits_for_ack_without_replaying_or_changing_underlying_job(self):
        f,w=self.worker()
        self.assertTrue(handle(w,w.device.capture(),0));self.assertTrue(handle(w,w.device.capture(),1))
        self.assertEqual(len(f.adb.taps),1)
        self.assertEqual(w.expected,{'finished_no_sale'});self.assertEqual(w.deadline,20)
        self.assertEqual(w.last_action,'cancel_sell');self.assertEqual(w.progress['count'],14)
        self.assertFalse(f.store.unresolved(w.id))
    def test_known_underlying_frame_acknowledges_dismissal_unknown_does_not(self):
        f,w=self.worker();handle(w,w.device.capture(),0)
        w.rec.navigation.facts.return_value={};w.rec.observation=Observation('unknown',{},{});w.world_cycle=None
        handle(w,w.device.capture(),1);self.assertTrue(f.store.flag(w.id,'siege_overlay_ack')['sent'])
        w.rec.observation=Observation('running',{},{});handle(w,w.device.capture(),2)
        self.assertEqual(f.store.flag(w.id,'siege_overlay_ack'),{});self.assertEqual(len(f.adb.taps),1)
    def test_unacknowledged_overlay_stops_after_one_input(self):
        f,w=self.worker();handle(w,w.device.capture(),0)
        gate=f.store.flag(w.id,'siege_overlay_ack');gate['at']=time.time()-21;f.store.flag(w.id,'siege_overlay_ack',gate)
        handle(w,w.device.capture(),22)
        self.assertTrue(w.paused.is_set());self.assertEqual(len(f.adb.taps),1)
    def test_pause_and_existing_unresolved_transaction_prevent_touch(self):
        f,w=self.worker();w.paused.set();handle(w,w.device.capture(),0)
        self.assertFalse(f.adb.taps)
        w.paused.clear();w.operation='unresolved';handle(w,w.device.capture(),1)
        self.assertFalse(f.adb.taps)

if __name__=='__main__':unittest.main()
