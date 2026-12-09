import unittest
from swmanager.tower_failure import parse_failure
from swmanager.vision import Observation
import test_safety as fixture

def rows(mode='Hard',floor=77):
    def line(text,x,y,w=160):return {'text':text,'words':[{'text':text,'x':x,'y':y,'width':w,'height':25}]}
    return [line('DEFEAT',420,80),line(f'시험의 탑 {floor}층({mode})',350,125,300),
            line('다시하기',260,300),line('그만하기',640,300)]

class FailureTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.t=self.w.tower_cycle
        self.t.task={'enabled':True,'target':'both','mode':'hard','verified_mode':'hard','phase':'battle',
                     'inflight':True,'batch_start':71,'batch_end':80,'current_floor':77,'cleared':{'hard':76}}

    def observed(self,state,facts):
        o=Observation(state,facts,{});self.w.rec.observation=o;self.w.streak=2;return o

    def test_parser_requires_trial_defeat_and_both_controls(self):
        result=parse_failure(rows(),(1000,562));self.assertTrue(result[0]['failure_verified'])
        self.assertEqual(result[0]['failed_floor'],77);self.assertEqual(result[0]['mode'],'hard')
        for index in range(4):
            altered=rows();altered.pop(index);self.assertIsNone(parse_failure(altered,(1000,562)))
        victory=rows();victory[0]['text']='VICTORY';self.assertIsNone(parse_failure(victory,(1000,562)))
        arena=rows();arena[1]['text']='아레나';self.assertIsNone(parse_failure(arena,(1000,562)))
        preparation=rows();preparation[2]['text']='전투 준비 6'
        self.assertTrue(parse_failure(preparation,(1000,562))[0]['failure_verified'])

    def test_retry_keeps_team_and_restarts_only_remaining_batch(self):
        facts=parse_failure(rows(),(1000,562))[0];facts.pop('state')
        self.f.screen('tower_defeat',facts,10)
        self.assertFalse(self.w.paused.is_set());self.assertEqual(self.w.last_action,'tower_retry_same_team')
        self.assertEqual(self.t.task['cleared'],{'hard':76})
        prep=self.observed('tower_preparation',{'floor':77,'team_count':5,'auto_progress':True})
        self.t.reconcile(prep,12);self.t.tick(prep,12)
        self.assertEqual(self.w.last_action,'tower_start_batch')
        self.assertEqual(self.t.task['batch_start'],77);self.assertEqual(self.t.task['batch_end'],80)
        self.assertEqual(len(self.f.adb.taps),2) # Retry + auto progress; no monster-card clicks.

    def test_defeat_result_advance_drops_false_clear_then_retries_same_floor(self):
        self.t.task.update(current_floor=67,batch_start=61,batch_end=70,cleared={'normal':100,'hard':67})
        o=self.observed('tower_defeat_result',{'defeat_verified':True,'failed_floor':67,'mode':'hard','continue_xy':[496,491]})
        self.t.reconcile(o,10);self.t.tick(o,10)
        self.assertEqual(self.t.task['cleared'],{'normal':100})
        self.assertEqual(self.w.last_action,'tower_advance_defeat')
        self.assertTrue(self.t.task['retry_pending'])
        self.t.tick(self.observed('tower_loot',{}),13)
        self.assertEqual(self.w.last_action,'tower_confirm_defeat_loot')
        self.t.tick(self.observed('tower_defeat_wait',{'defeat_verified':True}),14)
        self.assertEqual(len(self.f.adb.taps),2)
        self.t.tick(self.observed('tower_defeat',{'failure_verified':True,'retry_xy':[340,312]}),16)
        prep=self.observed('tower_preparation',{'floor':67,'team_count':5,'auto_progress':True})
        self.t.reconcile(prep,18);self.t.tick(prep,18)
        self.assertEqual(self.w.last_action,'tower_start_batch')
        self.assertEqual((self.t.task['batch_start'],self.t.task['batch_end']),(67,70))
        self.assertEqual(len(self.f.adb.taps),4)

    def test_every_defeat_in_one_batch_gets_its_own_result_taps(self):
        # 2026-12-09 20:38 훈익 노말 64층: the 4th defeat in batch 64-70 paused (tower_reward_unverified)
        # because the DEFEATED-screen tap limit (3) was counted per batch, not per defeat.
        self.t.task.update(mode='normal',verified_mode='normal',current_floor=64,batch_start=64,batch_end=70,
                           cleared={'normal':63})
        now=10
        for defeat in range(5):
            self.t.task['phase']='battle'
            o=self.observed('tower_defeat_result',{'defeat_verified':True,'failed_floor':64,'mode':'normal','continue_xy':[496,491]})
            self.t.tick(o,now)
            self.assertFalse(self.w.paused.is_set(),defeat)
            self.assertEqual(self.w.last_action,'tower_advance_defeat')
            now+=60

    def test_final_floor_retry_uses_single_start_without_changing_team(self):
        self.t.task.update(phase='retry',retry_pending=True,needs_reconcile=True,inflight=False,batch_end=100,cleared={'hard':99})
        prep=self.observed('tower_preparation',{'floor':100,'team_count':5,'auto_progress':False,'single_start_verified':True})
        self.t.reconcile(prep,10);self.t.tick(prep,10)
        self.assertEqual(self.w.last_action,'tower_start_final_retry')
        self.assertEqual((self.t.task['batch_start'],self.t.task['batch_end']),(100,100))
        self.assertEqual(self.t.task['cleared'],{'hard':99})
        self.assertEqual(len(self.f.adb.taps),1)

    def test_single_start_requires_final_floor_retry_and_five_monsters(self):
        for floor,retry,team in [(99,True,5),(100,False,5),(100,True,4),(None,True,5)]:
            self.t.task.update(phase='retry',retry_pending=retry,needs_reconcile=True,inflight=False,batch_end=100,cleared={'hard':99})
            prep=self.observed('tower_preparation',{'floor':floor,'team_count':team,'auto_progress':False,'single_start_verified':True})
            self.t.reconcile(prep,10);self.t.tick(prep,10)
        self.assertEqual(self.f.adb.taps,[])

    def test_actual_final_retry_preparation_image_and_unread_floor_stays_unknown(self):
        from pathlib import Path
        from PIL import Image
        from swmanager.vision import Recognizer
        root=Path(__file__).resolve().parents[1];r=Recognizer(root/'profiles/account1.json')
        im=Image.open(root/'profiles/templates/tower/preparation_hard_100.png').convert('RGB')
        o=r.recognize(im)
        self.assertEqual(o.state,'tower_preparation');self.assertEqual(o.facts.get('floor'),100)
        self.assertEqual(o.facts.get('team_count'),5);self.assertTrue(o.facts.get('single_start_verified'))
        self.assertFalse(o.facts['auto_progress'])
        for size in ((1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_preparation')
            self.assertIn(o.facts.get('floor'),(None,100)) # Never infer 100 from the registered buttons.

    def test_item_reward_confirmation_uses_observed_button(self):
        from pathlib import Path
        from PIL import Image
        from swmanager.vision import Recognizer
        root=Path(__file__).resolve().parents[1];r=Recognizer(root/'profiles/account1.json')
        raw=Image.open(root/'profiles/templates/tower/reward_item_hard100_live.png').convert('RGB')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_loot');self.assertEqual(o.facts.get('confirm_xy'),[500,470])
        border=Image.open(root/'profiles/templates/tower/reward_item_hard100_border.png').convert('RGB')
        for size in (border.size,(1280,720),(1920,1080)):
            o=r.recognize(border.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_loot');self.assertEqual(o.facts.get('confirm_xy'),[500,470])
        self.t.task.update(phase='result',inflight=True,batch_end=100,cleared={'hard':100})
        self.t.tick(self.observed('tower_loot',{'confirm_xy':[500,470]}),10)
        self.assertEqual(self.w.last_action,'tower_confirm_loot');self.assertTrue(self.t.task['loot_collected'])

    def test_final_reward_pass_offer_uses_own_close_position(self):
        from pathlib import Path
        from PIL import Image
        from swmanager.vision import Recognizer
        root=Path(__file__).resolve().parents[1];r=Recognizer(root/'profiles/account1.json')
        o=r.recognize(Image.open(root/'profiles/templates/tower/pass_offer_final_live.png').convert('RGB'))
        self.assertEqual(o.state,'dungeon_promotion');self.assertEqual(o.facts.get('close_xy'),[866,29])

    def test_completed_world_and_village_repeat_result(self):
        from pathlib import Path
        from PIL import Image
        from swmanager.vision import Recognizer
        root=Path(__file__).resolve().parents[1];r=Recognizer(root/'profiles/account1.json')
        o=r.recognize(Image.open(root/'profiles/templates/tower/world_after_hard100_live.png').convert('RGB'))
        self.assertEqual(o.state,'dungeon_map');self.assertEqual(o.facts.get('tower_back_xy'),[948,520])
        raw=Image.open(root/'profiles/templates/tower/background_finished_village_live.png').convert('RGB')
        for account in (1,2):
            r=Recognizer(root/f'profiles/account{account}.json')
            for size in (raw.size,(1002,564),(1280,720),(1920,1080)):
                o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'finished',(account,size,o.facts))
                self.assertEqual(o.facts.get('energy'),'673')

    def test_manual_pause_and_emergency_forbid_retry(self):
        facts={'failure_verified':True,'retry_xy':[340,312]};self.w.pause('user_pause')
        self.t.tick(self.observed('tower_defeat',facts),10);self.assertEqual(self.f.adb.taps,[])
        self.w.resume();self.w.emergency.set()
        self.t.tick(self.observed('tower_defeat',facts),12);self.assertEqual(self.f.adb.taps,[])

    def test_stale_retry_does_not_click_a_changed_screen(self):
        self.w.rec.changed=Observation('tower_preparation',{},{});self.w.rec.calls=1
        self.t.tick(self.observed('tower_defeat',{'failure_verified':True,'retry_xy':[340,312]}),10)
        self.assertEqual(self.f.adb.taps,[])

    def test_retry_attempts_bounded_and_fresh_combat_resets_them(self):
        o=self.observed('tower_defeat',{'failure_verified':True,'retry_xy':[340,312]})
        self.t.tick(o,10);self.t.tick(o,11);self.assertEqual(len(self.f.adb.taps),1)
        for now in (16,22,28):
            self.w.streak=2;self.t.tick(o,now)
        self.assertTrue(self.w.paused.is_set());self.assertEqual(len(self.f.adb.taps),3)
        self.w.resume()
        battle=self.observed('tower_battle',{'floor':77})
        self.t.reconcile(battle,30);self.t.tick(battle,30)
        self.assertFalse(self.w.paused.is_set());self.assertTrue(self.t.task['inflight'])
        self.assertNotIn('failure_clicks',self.w.store.flag(self.w.id,'tower_task'))

if __name__=='__main__':unittest.main()
