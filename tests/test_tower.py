import unittest,time
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer,Observation
from swmanager.remote import parse_command
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]

class TowerTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.t=self.w.tower_cycle
        self.t.start('test','both',lambda *a:None)
        self.t.task['phase']='enter' # Isolate floor/reward behavior from background setup.
        self.t.last_progress=0

    def step(self,state,facts,now):
        o=Observation(state,facts,{})
        self.w.rec.observation=o;self.w.streak=2
        return self.t.tick(o,now)

    def prep(self,floor=11):
        self.t.task['verified_mode']='normal'
        self.step('tower_preparation',{'floor':floor,'team_count':5,'auto_progress':True},2)

    def test_launch_persisted_and_not_repeated_on_resume(self):
        self.prep();self.assertEqual(len(self.f.adb.taps),1)
        self.assertTrue(self.w.store.flag(self.w.id,'tower_task')['inflight'])
        self.t.on_resume()
        self.step('tower_preparation',{'floor':11,'team_count':5,'auto_progress':True},4)
        self.assertEqual(len(self.f.adb.taps),1)

    def test_real_progress_required_and_next_batch(self):
        self.prep();self.step('tower_result',{'mode':'normal','cleared_floor':19,'continue_xy':[500,490]},4)
        self.assertEqual(self.t.task['cleared'],{'normal':19})
        self.assertEqual(len(self.f.adb.taps),1) # Observe an intermediate win; do not click it.
        self.step('tower_summary',{'mode':'normal','cleared_floor':20},6)
        self.assertEqual(self.t.task['cleared'],{'normal':20})
        self.step('tower_preparation',{'floor':21,'team_count':5,'auto_progress':True},8)
        self.assertEqual(self.t.task['batch_start'],21)
        self.assertEqual(self.t.task['batch_end'],30)

    def test_stop_missing_team_and_financial_guards(self):
        self.t.task['verified_mode']='normal'
        self.step('tower_preparation',{'floor':11,'team_count':4,'auto_progress':True},2)
        self.assertEqual(self.f.adb.taps,[])
        self.w.emergency.set();self.step('tower_preparation',{'floor':11,'team_count':5,'auto_progress':True},4)
        self.assertEqual(self.f.adb.taps,[])
        self.w.emergency.clear();self.w.operation='pending'
        self.step('tower_preparation',{'floor':11,'team_count':5,'auto_progress':True},6)
        self.assertEqual(self.f.adb.taps,[])

    def test_fresh_state_change_blocks_launch(self):
        self.w.rec.changed=Observation('unknown',{},{});self.w.rec.calls=1
        self.prep();self.assertFalse(self.t.task['inflight']);self.assertEqual(self.f.adb.taps,[])

    def test_launch_rejection_before_down_can_retry_but_uncertain_cannot(self):
        from swmanager.engine import WindowsInputError
        original=self.f.adb.tap
        def reject(point):raise WindowsInputError('windows_frame_expired')
        self.f.adb.tap=reject
        with self.assertRaises(WindowsInputError):self.prep()
        self.assertFalse(self.w.store.flag(self.w.id,'tower_task')['inflight'])
        def uncertain(point):
            original(point);raise WindowsInputError('windows_click_uncertain')
        self.f.adb.tap=uncertain
        with self.assertRaises(WindowsInputError):self.prep()
        self.assertTrue(self.w.store.flag(self.w.id,'tower_task')['inflight'])
        self.f.adb.tap=original;self.t.on_resume()
        self.step('tower_preparation',{'floor':11,'team_count':5,'auto_progress':True},4)
        self.assertEqual(len(self.f.adb.taps),1)

    def test_unknown_animation_waits_but_persistent_popup_stops(self):
        self.prep();self.step('unknown',{},10);self.step('unknown',{},100)
        self.assertFalse(self.w.paused.is_set())
        self.step('tower_battle',{},150);self.step('unknown',{},180)
        self.assertFalse(self.w.paused.is_set())
        self.step('unknown',{},370)
        self.assertTrue(self.w.paused.is_set());self.assertEqual(len(self.f.adb.taps),1)

    def test_unexpected_preparation_never_starts_new_batch(self):
        self.prep();self.step('tower_preparation',{'floor':12,'team_count':5,'auto_progress':True},40)
        self.assertTrue(self.w.paused.is_set());self.assertEqual(len(self.f.adb.taps),1)

    def test_reward_retries_bounded(self):
        self.prep()
        for now in (4,10,16,22):
            self.step('tower_result',{'mode':'normal','cleared_floor':20,'continue_xy':[496,491]},now)
        self.assertEqual(len(self.f.adb.taps),4)
        self.assertTrue(self.w.paused.is_set())

    def test_normal_then_hard_then_observed_dungeon_return(self):
        self.prep(91)
        self.step('tower_summary',{'mode':'normal','cleared_floor':100},4)
        self.assertEqual(self.t.task['mode'],'hard');self.assertTrue(self.t.active)
        self.assertIsNone(self.t.task['current_floor'])
        self.assertTrue(Path(self.t.task['proofs']['normal-100']).exists())
        self.t.task.update(inflight=True,batch_end=100,batch_start=91,verified_mode='hard')
        self.step('tower_summary',{'mode':'hard','cleared_floor':100},6)
        self.assertEqual(self.t.task['phase'],'return');self.assertTrue(self.t.active)
        from unittest.mock import patch
        with patch.object(self.w,'start_remote') as handoff:
            self.step('dungeon_home',{'menu':'basic'},8)
            self.assertFalse(self.t.active)
            self.assertEqual(handoff.call_args.args[1],'dungeon:death')   # 2026-12-09: own dungeon, not Dragon
        self.step('running',{},10);self.assertFalse(self.t.active)

    def test_cancel_preserves_launch_and_pauses_only_this_account(self):
        other,_,_=self.f.worker('a2');other.pause('user_pause')
        self.prep();self.t.cancel()
        self.assertTrue(self.t.task['inflight']);self.assertFalse(self.t.active)
        self.assertTrue(self.w.paused.is_set());self.assertTrue(other.paused.is_set())

    def test_account_commands(self):
        for n in (1,2,3):
            self.assertEqual(parse_command(f'{n}번 시험의탑 전체'),(f'account{n}','tower:both'))
            self.assertEqual(parse_command(f'{n}번 시험의탑 중지'),(f'account{n}','tower:stop'))

    def test_manual_stop_overrides_existing_automatic_pause(self):
        self.w.pause('unknown_screen_persisted');self.w.pause('user_pause')
        self.assertEqual(self.w.reason,'user_pause')
        self.w.reason='unknown_screen_persisted' # Legacy persisted recovery context.
        self.w.rec.observation=Observation('running',{},{});self.w.next_recovery_check=0
        self.w.check_recovery(10);self.w.check_recovery(100)
        self.assertTrue(self.w.paused.is_set());self.assertEqual(self.f.adb.taps,[])

    def test_batch_report_does_not_claim_stale_exact_floor(self):
        from swmanager.reports import tower_activity
        self.prep()
        self.t.task['updated']=1
        text=tower_activity({'tower':self.t.task})
        self.assertIn('11층 마지막 확인값',text)
        self.assertIn('중단',tower_activity({'tower':self.t.task,'paused':True}))
        self.t.task['phase']='result'
        self.assertIn('20층 보상 수령 중',tower_activity({'tower':self.t.task}))
        self.t.task['enabled']=False
        self.assertIn('전투 진행 중 · 층수 확인 중',tower_activity({'tower':self.t.task,'state':'tower_battle'}))

    def test_unverified_result_waits_without_claiming_completion(self):
        self.prep();self.step('tower_result',{},5);self.step('tower_result',{},130)
        self.assertEqual(self.t.task['cleared'],{})
        self.assertTrue(self.w.paused.is_set());self.assertEqual(len(self.f.adb.taps),1)

    def test_running_tower_does_not_block_pause_and_cancel_commands(self):
        import test_remote_and_images as remote_fixture
        f=remote_fixture.RemoteTests();f.setUp();self.addCleanup(f.doCleanups)
        c=f.commands
        c.db.execute("INSERT INTO commands VALUES('tower-job','owner','account1','tower:both',9999999999,'running','')")
        c.handle('owner','1번 일시정지');c.handle('owner','1번 시험의탑 중지')
        self.assertEqual(c.db.execute("SELECT count(*) FROM commands WHERE status='queued'").fetchone()[0],2)
        self.assertEqual(f.f.adb.taps,[])

    def test_actual_frames_multiple_resolutions(self):
        r=Recognizer(ROOT/'profiles/account2.json');root=ROOT/'profiles/templates/tower'
        cases={'choice':'tower_choice','map_normal':'tower_map','map_hard':'tower_map',
               'modes':'tower_modes','preparation_normal_1':'tower_preparation',
               'preparation_normal_11':'tower_preparation','preparation_hard_1':'tower_preparation',
               'preparation_normal_21':'tower_preparation','summary_normal_20':'tower_summary',
               'battle_auto':'tower_battle','victory_normal_10':'tower_result',
               'chest_normal_10':'tower_chest','loot_normal_10':'tower_loot','summary_normal_10':'tower_summary',
               'victory_normal_20':'tower_result','chest_normal_20':'tower_chest'}
        cases['victory_normal_30']='tower_result'
        cases['battle_boss_50']='tower_battle'
        for pattern,state in [('preparation_*_*.png','tower_preparation'),('victory_normal_[0-9]*.png','tower_result'),('chest_normal_*.png','tower_chest'),('summary_normal_*.png','tower_summary'),('loot_normal_*.png','tower_loot')]:
            for path in root.glob(pattern):
                if path.stem.rsplit('_',1)[-1].isdigit():cases[path.stem]=state
        for name,state in cases.items():
            source=Image.open(root/(name+'.png')).convert('RGB')
            for size in (source.size,(1280,720),(1920,1080)):
                facts=r.tower.facts(source.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(facts.get('state'),state,(name,size,facts))
                if name.startswith('preparation'):
                    deadline=time.monotonic()+15
                    while facts.get('floor') is None and time.monotonic()<deadline:
                        time.sleep(.1);facts=r.tower.facts(source.resize(size,Image.Resampling.LANCZOS))
                    self.assertEqual(facts.get('floor'),int(name.rsplit('_',1)[-1]),(name,size,facts))
                    self.assertEqual(facts.get('team_count'),3 if 'partial' in name else 5)
                if state in {'tower_result','tower_chest','tower_summary'}:
                    self.assertEqual(facts.get('cleared_floor'),int(name.rsplit('_',1)[-1]),(name,size,facts))
        world=Image.open(root/'world.png').convert('RGB')
        self.assertIsNotNone(r.recognize(world).facts.get('tower_xy'))
        for floor in (11,15,20):
            source=Image.open(root/f'battle_floor_{floor}.png').convert('RGB')
            for size in (source.size,(1280,720),(1920,1080)):
                facts=r.tower.facts(source.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(facts.get('state'),'tower_battle')
                self.assertEqual(facts.get('floor'),floor,(floor,size,facts))
        for size in ((1011,569),(1280,720),(1920,1080)):
            source=Image.open(root/'map_normal_capture.png').convert('RGB').resize(size,Image.Resampling.LANCZOS)
            self.assertEqual(r.tower.facts(source).get('floor'),11)
        for name,floor in [('map_normal',1),('map_hard',1),('map_normal_11',11)]:
            source=Image.open(root/(name+'.png')).convert('RGB')
            for size in (source.size,(1280,720),(1920,1080)):
                self.assertEqual(r.tower.facts(source.resize(size,Image.Resampling.LANCZOS)).get('floor'),floor,(name,size))
        for name in ('victory','package_offer','preparation'):
            self.assertFalse(r.tower.facts(Image.open(ROOT/'profiles/templates/arena'/(name+'.png')).convert('RGB')))

if __name__=='__main__':unittest.main()
