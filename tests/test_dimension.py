import unittest
from pathlib import Path
from PIL import Image
from swmanager.dimension import DimensionCycle,DimensionVision,REGIONS
from swmanager.vision import Observation,Recognizer
from swmanager.remote import parse_command
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]

class DimensionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.c=DimensionCycle(self.w);self.c.start('all')

    def obs(self,state,**facts):return Observation(state,facts,{})

    def test_all_regions_and_commands(self):
        self.assertEqual(len(self.c.task['regions']),6)
        for key,(name,_) in REGIONS.items():
            for number in (1,2,3):self.assertEqual(parse_command(f'{number}번 차원 {name}'),(f'account{number}','dimension:'+key))
        self.assertEqual(parse_command('1번 차원 순환'),('account1','dimension:all'))
        self.assertEqual(parse_command('2번 차원 중지'),('account2','dimension:stop'))
        from swmanager.tower_text import parse
        self.assertEqual(parse('5 × 10','dimension_cost'),{'red_cost':5,'repeat':10})
        self.assertEqual(parse('5x30','dimension_cost'),{'red_cost':5,'repeat':30})
        for text in ('9x30','5x20','5x100','50x30','?x30'):
            self.assertIsNone(parse(text,'dimension_cost'))
        o=self.obs('dimension_preparation',region='karzhan',stage=5,red_cost=5,repeat=10,repeat_xy=[791,357])
        self.assertEqual(self.c.decide(o)[0],'dimension_set_thirty')

    def test_channel_admission_and_label_with_old_nonfinancial_command(self):
        import tempfile,threading
        from types import SimpleNamespace
        from swmanager.remote import RemoteCommands
        with tempfile.TemporaryDirectory() as d:
            m=SimpleNamespace(workers=[self.w],emergency=threading.Event())
            c=RemoteCommands(m,Path(d)/'remote.sqlite3')
            self.addCleanup(c.db.close)
            c.db.execute("INSERT INTO commands VALUES('old','owner',?,'arena',0,'uncertain','old')",(self.w.id,))
            # The safety fixture uses a1; use a real account id for admission.
            self.w.id='account1'
            c.db.execute("UPDATE commands SET account='account1'")
            result=c.handle('owner','1번 차원 순환')
            self.assertIn('5단계',str(result))
            self.assertEqual(c.db.execute("SELECT action FROM commands WHERE status='queued'").fetchone()[0],'dimension:all')
            c.db.close()

    def test_never_lower_stage_or_yellow_recharge(self):
        for key in REGIONS:
            self.c.task['regions']=[key];self.c.task['index']=0
            for stage in (1,2,3,4,None):
                a=self.c.decide(self.obs('dimension_list',region=key,guardian_selected=True,stage=stage))
                self.assertEqual(a[0],'dimension_scroll_stages')
            for invalid in ({'stage':4,'red_cost':5},{'stage':5,'red_cost':9}):
                with self.assertRaises(ValueError):self.c.decide(self.obs('dimension_preparation',region=key,repeat=30,**invalid))
            for s in ('shop','charge_method','energy_required','purchase_confirm'):
                self.assertIsNone(self.c.decide(self.obs(s,energy='1',balance='99999')))

    def test_only_full_verified_batch_advances(self):
        for n in range(31):
            self.c.task.update(index=0,enabled=True,phase='running',completed={})
            self.c.decide(self.obs('dimension_finished',region='karzhan',stage=5,count=n,complete_verified=True,select_xy=[110,485]))
            self.assertEqual(self.c.task['index'],1 if n==30 else 0)
        self.c.task.update(index=0,enabled=True,phase='running',completed={})
        self.c.decide(self.obs('dimension_finished',region='karzhan',stage=5,count=30,complete_verified=False))
        self.assertFalse(self.c.task['completed'])

    def test_lock_failure_shortage_preserve_evidence(self):
        self.c.decide(self.obs('dimension_list',region='karzhan',guardian_selected=True,stage=5,locked=True,close_xy=[899,51]))
        self.assertEqual(self.c.current(),'ellunia');self.assertEqual(self.c.task['skipped']['karzhan'],'5단계 잠김')
        retry=self.c.decide(self.obs('dimension_defeat',region='ellunia',failure_verified=True,retry_xy=[400,300]))
        self.assertEqual(retry[0],'dimension_retry');self.assertFalse(self.c.task['completed'])
        self.c.decide(self.obs('dimension_shortage',close_xy=[500,400]))
        self.assertEqual(self.c.task['phase'],'exit_sale');self.assertEqual(self.c.current(),'ellunia')
        self.assertIsNone(self.c.decide(self.obs('dimension_finished',region='ellunia',stage=5,red_energy=4,retry_verified=True)))
        self.assertEqual(self.c.decide(self.obs('dimension_preparation',cancel_xy=[870,515]))[0],'dimension_cancel_preparation')
        for energy in (0,4,149,150):
            self.assertEqual(self.c.decide(self.obs('dimension_regions',red_energy=energy,regions={'ellunia':[840,375]}))[0],'dimension_close_result')
        self.assertTrue(self.c.active) # Rewards must be settled before handoff.

    def test_interrupted_start_manual_and_emergency_never_repeat_input(self):
        self.c.task['inflight']=True
        o=self.obs('dimension_preparation',region='karzhan',stage=5,red_cost=5,repeat=30,start_xy=[870,424])
        self.assertIsNone(self.c.decide(o))
        for event in (self.w.paused,self.w.emergency):
            event.set();self.assertTrue(self.c.tick(o,100));event.clear()
        self.assertEqual(self.f.adb.taps,[])

    def test_hazard_and_ordinary_pause_remain_available(self):
        self.w.dimension_cycle=self.c
        result=[]
        self.w.start_remote('pause-id','pause',lambda *args:result.append(args))
        self.assertTrue(self.w.paused.is_set());self.assertTrue(self.c.active)
        self.assertEqual(result[0][1],'succeeded')
        self.w.paused.clear()
        self.c.tick(self.obs('macro_test'),100)
        self.assertTrue(self.w.paused.is_set());self.assertEqual(self.w.reason,'macro_test')
        self.assertEqual(self.f.adb.taps,[])

    def test_verified_failure_parser_for_every_guardian(self):
        from swmanager.tower_failure import parse_failure
        def row(text,x,y,w=200):return {'text':text,'words':[{'text':text,'x':x,'y':y,'width':w,'height':24}]}
        for key,(_,name) in REGIONS.items():
            for word in ('DEFEATED','전투 실패','패배'):
                lines=[row(name+' - 5단계',250,80),row(word,400,120),row('전투 준비',280,280),row('그만하기',610,280)]
                f=parse_failure(lines,(1000,562),dimension=True)
                self.assertEqual(f[0]['region'],key);self.assertEqual(f[0]['state'],'dimension_defeat')
                self.assertIsNone(parse_failure(lines[:-1],(1000,562),dimension=True))
                self.assertIsNone(parse_failure([row(name+' - 4단계',250,80)]+lines[1:],(1000,562),dimension=True))

    def test_actual_anchors_and_negative_yellow_frames(self):
        v=DimensionVision(ROOT/'profiles')
        for name,state in [('regions-top','dimension_regions'),('regions-bottom','dimension_regions'),('karzhan-list','dimension_list'),('ellunia-locked','dimension_list'),('karzhan-prep','dimension_preparation')]:
            raw=Image.open(ROOT/'qa-native/dimension'/f'{name}.jpg').convert('RGB')
            for size in (raw.size,(1280,720),(1920,1080)):
                im=raw.resize(size,Image.Resampling.LANCZOS);facts=v.facts(im,im.resize((1000,562),Image.Resampling.LANCZOS))
                self.assertEqual(facts.get('state'),state,(name,size,facts))
                if name=='ellunia-locked':self.assertTrue(facts['locked']);self.assertFalse(facts['unlocked'])
        for name in ('home_progress_28_20261016','home_complete_account1_20261016'):
            raw=Image.open(ROOT/'profiles/templates/arena'/f'{name}.png').convert('RGB')
            self.assertFalse(v.facts(raw,raw.resize((1000,562),Image.Resampling.LANCZOS)))

    def test_actual_red_charge_dialog_only_closes_and_waits(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        raw=Image.open(ROOT/'profiles/templates/arena/other_energy_notice.png').convert('RGB')
        o=r.recognize(raw)
        self.assertEqual(o.state,'dungeon_other_energy_notice')
        self.w.rec.observation=o;self.w.streak=2
        self.c.tick(o,100)
        self.assertEqual(self.c.task['phase'],'exit_sale')
        self.assertFalse(self.c.task['completed'])
        self.assertEqual(self.w.last_action,'dimension_close_shortage')
        self.assertEqual(len(self.f.adb.taps),1)

    def test_mobile_summary_shows_red_and_yellow_energy_for_dimension(self):
        # 2026-11-09 user request: red energy is shown on every card, next to energy.
        from swmanager.reports import account_summary
        s={'id':'account1','last_seen':100,'state':'dimension_running','energy':1,
           'dimension':{'enabled':True,'regions':['inferath'],'index':0,'count':28,'phase':'running','red_energy':90}}
        c=account_summary(s,100)
        self.assertIn('인페라스',c['title']);self.assertEqual(c['progress'],'28 / 30회')
        self.assertIn('붉은 번개 90',c['resources']);self.assertTrue(c['resources'].startswith('번개 1'))

    def test_natural_shortage_result_and_rewards_warning_do_not_restart(self):
        r=Recognizer(ROOT/'profiles/account1.json');r.dimension.enabled=True
        raw=Image.open(ROOT/'qa-native/dimension/actual-shortage.jpg').convert('RGB')
        o=r.recognize(raw)
        self.assertEqual(o.state,'dimension_rewards_pending')
        self.c.task.update(red_energy=1,count=19)
        self.w.rec.observation=o;self.w.streak=2
        self.c.tick(o,100)
        self.assertEqual(self.w.last_action,'dimension_cancel_rewards')
        self.assertEqual(self.c.task['count'],19);self.assertEqual(self.c.task['phase'],'exit_sale')
        self.assertIsNone(self.c.decide(self.obs('dimension_finished',region='karzhan',stage=5,red_energy=1,count=19,retry_verified=True)))
        self.assertFalse(self.c.task['completed'])

    def test_depleted_exit_reuses_audited_sale_before_dungeon_handoff(self):
        w=self.w;w.dimension_cycle=self.c
        w.crystal_blocked=True;w.balance_probe_due=True
        self.c.task.update(phase='energy_wait',count=19,red_energy=1)
        self.c.decide(self.obs('dimension_finished',region='karzhan',stage=5,red_energy=5))
        self.assertTrue(self.c.exiting) # Existing waiting task migrates even after energy regenerates.
        result=self.obs('finished',dimension_sale_context=True,region='karzhan',stage=5,
                        count=19,red_energy=5,select_xy=[133,485])
        for action,o,now in (
            ('open_sell',result,100),
            ('sell',self.obs('sell_select',targets='2'),102),
            ('confirm_sell',self.obs('sell_confirm',sale_confirmed=True),104),
            ('open_sell',result,106),
            ('cancel_sell',self.obs('sell_select',targets='0'),108)):
            w.rec.observation=o
            w.tick(now);w.tick(now+.1)
            self.assertEqual(w.last_action,action,(action,w.reason))
        self.assertFalse(w.operation);self.assertFalse(w.store.unresolved(w.id))
        self.assertEqual(w.expected,{'finished_no_sale'})
        w.rec.observation=result
        w.tick(110);w.tick(110.1)
        self.assertEqual(w.last_action,'dimension_select_dungeon')
        self.assertTrue(self.c.task['sale_verified'])
        self.assertTrue(self.c.active)
        self.assertEqual(self.c.decide(self.obs('dimension_regions'))[0],'dimension_world_tab')
        self.c.decide(self.obs('dungeon_world'))
        self.assertFalse(self.c.active);self.assertEqual(self.c.task['phase'],'exited')
        self.assertEqual(self.c.task['count'],19);self.assertFalse(self.c.task['completed'])
        self.assertFalse(any(name in {'open_charge','select_product','restart'} for _,name in w.history))

    def test_exit_does_not_yield_unresolved_purchase_or_unverified_sale(self):
        self.c.begin_exit();self.w.dimension_cycle=self.c
        o=self.obs('finished',dimension_sale_context=True,select_xy=[133,485])
        self.assertIsNone(self.c.decide(o))
        self.assertTrue(self.c.active);self.assertFalse(self.c.task.get('sale_verified'))
        self.w.operation=self.w.store.begin(self.w.id,'purchase',self.w.period(),90,2,180)
        self.assertTrue(self.c.tick(o,100));self.assertEqual(self.f.adb.taps,[])

    def test_every_partial_count_exits_without_inventing_a_clear(self):
        for key in REGIONS:
            for count in range(31):
                self.c.task.update(regions=[key],index=0,enabled=True,phase='running',completed={})
                self.c.decide(self.obs('dimension_finished',region=key,stage=5,count=count,
                                      red_energy=count%5,complete_verified=count==30))
                self.assertTrue(self.c.exiting)
                self.assertEqual(self.c.task['count'],count)
                self.assertEqual(self.c.task['completed'],{key:30} if count==30 else {})

    def test_actual_shortage_and_sale_adapter_keep_red_separate(self):
        r=Recognizer(ROOT/'profiles/account1.json');r.dimension.enabled=True
        self.c.task.update(regions=['inferath'],index=0)
        im=Image.open(ROOT/'qa-native/dimension-exit/account1-shortage.png').convert('RGB')
        for size in (im.size,(1280,720),(1920,1080)):
            raw=im.resize(size,Image.Resampling.LANCZOS)
            r.dimension.exiting=False;o=r.recognize(raw)
            self.assertEqual(o.state,'dimension_finished')
            self.assertTrue(o.facts['energy_shortage_verified'])
            self.assertEqual(o.facts['count'],19)
            self.c.task.update(phase='running')
            self.c.decide(o);self.assertTrue(self.c.exiting)
            r.dimension.exiting=True;o=r.recognize(raw)
            self.assertEqual(o.state,'finished');self.assertTrue(o.facts['dimension_sale_context'])
            self.assertNotIn('energy',o.facts);self.assertEqual(o.facts['red_energy'],5)
