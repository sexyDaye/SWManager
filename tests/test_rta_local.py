"""Saved-screen status contracts and isolated device/strategy execution."""
import json,struct,subprocess,tempfile,threading,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from PIL import Image
from rta_local.device import MuMuDevice,DeviceError,InputUncertain
from rta_local.policy import target_order,DraftPolicy,LocalController
from rta_local.runner import LocalManager,PolicyAdapter,AccountSession
from rta_local.status_effects import DebuffReader
from swmanager.skill_catalog import SkillPlanner,UnitState
from swmanager.world_arena_screen import ArrowTargets
from swmanager.world_arena import Controller
from swmanager.world_arena import Action
from swmanager.world_arena_runtime import GuardedDispatcher
from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.world_arena_live import WorldVision
from swmanager.vision import Recognizer
import numpy as np

ROOT=Path(__file__).resolve().parents[1]

class PriorityTests(unittest.TestCase):
    def unit(self,name,hp,debuffs=(),affinity='green',**kw):
        return UnitState(name,hp,debuffs=set(debuffs),affinity=affinity,**kw)
    def test_debuff_and_low_hp_precedes_debuff_only_and_element(self):
        a=self.unit('low',.2,['one'],'red');b=self.unit('many',.9,['a','b','c'],'green')
        self.assertEqual(target_order([b,a])[0].id,'low')
    def test_latest_user_request_finishes_critical_hp_before_healthy_debuffed_target(self):
        self.assertEqual(target_order([self.unit('critical',.01),self.unit('debuff',1,['x'],'green')])[0].id,'critical')
    def test_within_critical_hp_finishing_lower_hp_precedes_element_and_effect_count(self):
        self.assertEqual(target_order([self.unit('one',.2,['x'],'red'),self.unit('two',.3,['x','y'],'green')])[0].id,'one')
    def test_hp_precedes_element_when_no_debuffs(self):
        self.assertEqual(target_order([self.unit('green',1),self.unit('red',.1,affinity='red')])[0].id,'red')
    def test_invalid_dead_and_unselectable_units_are_excluded(self):
        units=[self.unit('dead',0,['a'],alive=False),self.unit('blocked',.01,['a'],selectable=False),
               self.unit('nan',float('nan')),self.unit('valid',.7)]
        self.assertEqual([u.id for u in target_order(units)],['valid'])
    def test_changing_affinity_does_not_change_any_priority(self):
        a=self.unit('a',.2,['x'],'green');b=self.unit('b',.9,['x'],'red')
        expected=[u.id for u in target_order([a,b])];a.affinity='red';b.affinity='green'
        self.assertEqual([u.id for u in target_order([a,b])],expected)

class PlannerContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json');cls.planner.target_policy='debuff_hp'
    def test_skill_planner_consumes_hp_debuff_policy_with_current_legal_mask(self):
        p=self.planner;a=UnitState('self',1);targets=[UnitState('weak',.1,affinity='red',debuffs={'observed'}),UnitState('other',1,affinity='green')]
        ready={s:True for s in p.monsters['14714']['active_skill_ids']}
        choice=p.choose('14714',a,[a],targets,ready)
        self.assertEqual(choice.target_id,'weak')
        masked=p.choose('14714',a,[a],targets,ready,{s:{'other'} for s in ready},provoked=True)
        self.assertEqual((masked.slot,masked.target_id),(1,'other'))
    def test_passives_never_become_action_candidates(self):
        p=self.planner;a=UnitState('self',1);e=UnitState('enemy',.1,debuffs={'x'})
        passive={s:True for s in p.monsters['16615']['skill_ids'] if p.skills[str(s)]['passive']}
        self.assertIsNone(p.choose('16615',a,[a],[e],passive))
    def test_both_photographed_rosters_have_complete_offline_skill_and_icon_assets(self):
        for account in ['account1','account2']:
            profile=json.loads((ROOT/f'profiles/rta-local-{account}.json').read_text(encoding='utf8'))
            self.assertGreaterEqual(len(profile['favorites']),10)
            for identity in profile['favorites']:
                self.assertTrue((ROOT/profile['portraits'][identity]).is_file())
                for sid in self.planner.monsters[identity]['skill_ids']:
                    self.assertTrue((ROOT/profile['skill_icons']/self.planner.skills[str(sid)]['icon_filename']).is_file(),str(sid))
    def test_all_enabled_photo_identities_are_distinct_in_their_own_account(self):
        for account in ['account1','account2']:
            profile=json.loads((ROOT/f'profiles/rta-local-{account}.json').read_text(encoding='utf8'))
            controller=Controller(account,profile['favorites'],planner=self.planner)
            vision=WorldVision(ROOT/'profiles',Recognizer(ROOT/f'profiles/{account}.json').energy_bank)
            adapter=WorldScreenAdapter(account,controller,vision,profile,ROOT)
            for identity,path in profile['portraits'].items():
                with self.subTest(account=account,identity=identity):
                    self.assertEqual(adapter.identity(np.asarray(Image.open(ROOT/path).convert('RGB')))[0],identity)
    def test_local_draft_prefers_composition_gaps_and_speed_leader(self):
        policy=DraftPolicy(self.planner)
        order=policy.pick_order(['16615','18611','13812'],['16611'])
        self.assertEqual(set(order),{'16615','18611','13812'})
        self.assertNotEqual(order[0],'16615')
        self.assertEqual(policy.leader(['16615','13812'],{}, {'16615','13812'}),'13812')


    def test_matchup_profiles_distinguish_elemental_kits_and_team_effects(self):
        draft=DraftPolicy(self.planner)
        self.assertEqual(set(draft.enemy),set(self.planner.monsters))
        self.assertIn('speed_cap',draft.enemy['16613'].threats)
        self.assertNotIn('speed_cap',draft.enemy['16615'].threats)
        self.assertIn('crit_react',draft.enemy['16615'].threats)
        self.assertIn('team_atb',draft.own['16615'].answers)
        self.assertNotIn('team_atb',draft.own['35913'].answers)
        self.assertNotIn('team_atb',draft.own['19215'].answers)
        self.assertNotIn('team_cleanse',draft.own['21811'].answers)
        self.assertIn('team_immunity',draft.own['18611'].answers)
        self.assertNotIn('team_immunity',draft.own['16811'].answers)
        self.assertIn('buff_punish',draft.enemy['15715'].threats)
        self.assertIn('burst',draft.enemy['31315'].threats)

    def test_individual_opponent_changes_rank_and_keeps_available_set(self):
        draft=DraftPolicy(self.planner)
        owned=['19212','26113','23711','18611','21811','35913']
        speed=draft.pick_order(owned,[],'account2',['16613'],2)
        strip=draft.pick_order(owned,[],'account2',['15714','15715'],2)
        self.assertEqual(set(speed),set(owned))
        self.assertEqual(set(strip),set(owned))
        self.assertNotEqual(speed,strip)
        self.assertLess(speed.index('35913'),speed.index('26113'))
        self.assertLess(strip.index('23711'),strip.index('26113'))

    def test_ban_reacts_to_own_speed_dependency_and_leader_reacts_to_surviving_leo(self):
        draft=DraftPolicy(self.planner)
        ids={'wind':'16613','dark':'16615','reviver':'13812','stripper':'15715'}
        self.assertEqual(draft.ban(list(ids),ids,['26113','25313'],'account2'),'wind')
        # 2026-12-04: Leo limits speed to Leo's own speed, which the lead raises -> the speed lead still leads
        # (top-player replays with Leo + a speed leader: speed lead 18/38, defense 12, HP 7)
        self.assertEqual(draft.leader(['16613','13812','35913'],{}, {'13812','35913'}),'13812')
        self.assertEqual(draft.leader(['13812','35913'],{}, {'13812','35913'}),'13812')

class StatusReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p=json.loads((ROOT/'profiles/world-arena-account1.json').read_text(encoding='utf8'))
        cls.arrows=ArrowTargets(Image.open(ROOT/p['arrow_reference']),p['arrow_boxes'])
    def test_captured_red_status_strips_count_three_five_and_five_without_nested_duplicates(self):
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-debuff-occlusion.jpg')
        targets=self.arrows.visible_enemy_health(image)
        decoded=DebuffReader().read(image,targets)
        self.assertEqual([len(u['debuffs']) for u in decoded],[3,5,5])
        self.assertTrue(all(u['debuff_evidence'] for u in decoded))
    def test_actual_blue_buffs_and_red_affinity_arrows_are_not_debuffs(self):
        image=Image.open(ROOT/'qa-native/world-arena-20261103/leo-turn.jpg')
        decoded=DebuffReader().read(image,self.arrows.visible_enemy_health(image))
        self.assertTrue(decoded);self.assertTrue(all(not u['debuffs'] for u in decoded))
    def test_no_hp_context_never_invents_effect_targets(self):
        self.assertEqual(DebuffReader().read(Image.new('RGB',(1000,562)),[]),[])

class TransportContracts(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.stop=threading.Event();self.path=Path(self.tmp.name)/'vm.json'
        self.path.write_text(json.dumps({'vm':{'nat':{'port_forward':{'adb':{'host_port':16384}}}}}))
        self.run=Mock(return_value=SimpleNamespace(returncode=0,stdout=b'',stderr=b''))
        self.device=MuMuDevice('adb.exe',self.path,'127.0.0.1:16384',self.stop,run=self.run)
        self.device.last_size=(1920,1080)
        self.device.last_capture_at=time.monotonic()
    def test_touches_are_sent_to_explicit_device_with_no_desktop_mouse(self):
        self.device.tap((900,300))
        self.assertEqual(self.run.call_args.args[0],['adb.exe','-s','127.0.0.1:16384','shell','input','touchscreen','tap','900','300'])
    def test_binding_change_blocks_input_instead_of_guessing_other_account(self):
        self.path.write_text(json.dumps({'vm':{'nat':{'port_forward':{'adb':{'host_port':16416}}}}}))
        with self.assertRaisesRegex(DeviceError,'binding'):self.device.tap((10,20))
        self.run.assert_not_called()
    def test_emergency_stop_prevents_device_command(self):
        self.stop.set()
        with self.assertRaises(DeviceError):self.device.tap((10,20))
        self.run.assert_not_called()
    def test_uncertain_input_is_never_automatically_retried(self):
        self.run.side_effect=subprocess.TimeoutExpired('adb',2)
        with self.assertRaises(InputUncertain):self.device.tap((10,20))
        self.assertEqual(self.run.call_count,1)
    def test_coordinates_are_validated_against_current_device_frame(self):
        for point in [(1920,0),(-1,0),(True,3),(float('nan'),3)]:
            with self.subTest(point=point),self.assertRaises(DeviceError):self.device.tap(point)
        self.run.assert_not_called()
    def test_raw_capture_headers_preserve_pixels_and_never_inject_input(self):
        pixels=bytes([5,10,15,255])*320*240
        for header in [struct.pack('<III',320,240,1),struct.pack('<IIII',320,240,1,0)]:
            decoded=MuMuDevice.decode_raw(header+pixels)
            self.assertEqual(decoded.size,(320,240));self.assertEqual(decoded.getpixel((1,1)),(5,10,15))
        self.run.assert_not_called()
    def test_one_slow_device_does_not_hold_the_other_devices_input_lock(self):
        entered=threading.Event();release=threading.Event();done=threading.Event()
        def slow(*args,**kw):entered.set();release.wait(2);return SimpleNamespace(returncode=0,stdout=b'')
        self.device.run=slow
        other_path=Path(self.tmp.name)/'other.json'
        other_path.write_text(json.dumps({'vm':{'nat':{'port_forward':{'adb':{'host_port':16416}}}}}))
        other=MuMuDevice('adb',other_path,'127.0.0.1:16416',self.stop,run=self.run);other.last_size=(1920,1080);other.last_capture_at=time.monotonic()
        thread=threading.Thread(target=self.device.tap,args=((10,20),));thread.start();self.assertTrue(entered.wait(1))
        worker=threading.Thread(target=lambda:(other.tap((30,40)),done.set()));worker.start()
        try:self.assertTrue(done.wait(.3),'second account blocked behind first')
        finally:release.set();thread.join(2);worker.join(2)
        self.assertEqual(self.run.call_args.args[0][2],'127.0.0.1:16416')
    def test_duplicate_serials_rejected_before_any_worker_or_input(self):
        config={'accounts':[{'id':'account1','serial':'same'},{'id':'account2','serial':'same'}]}
        with self.assertRaisesRegex(ValueError,'Duplicate'):LocalManager(self.tmp.name,config)
    def test_stale_device_frame_never_sends_touch(self):
        self.device.last_capture_at=time.monotonic()-1
        with self.assertRaisesRegex(DeviceError,'expired'):self.device.tap((20,30))
        self.run.assert_not_called()

class SessionIsolation(unittest.TestCase):
    def test_two_real_runtime_instances_keep_planners_requests_ledgers_and_faults_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);stop=threading.Event();accounts=[];sessions=[]
            for account in ['account1','account2']:
                spec=json.loads((ROOT/f'profiles/rta-local-{account}.json').read_text(encoding='utf8'))
                for key in ['catalog','skill_icons','arrow_reference','draft_reference']:spec[key]=str(ROOT/spec[key])
                spec['portraits']={k:str(ROOT/v) for k,v in spec['portraits'].items()}
                path=root/f'{account}.json';path.write_text(json.dumps(spec),encoding='utf8')
                accounts.append({'id':account,'profile':str(ROOT/f'profiles/{account}.json'),
                                 'world_arena_profile':str(path),'serial':account,'vm_config':'unused'})
            config={'accounts':accounts,'adb_executable':'unused'}
            try:
                for account in accounts:
                    session=AccountSession(root,config,account,stop,device_factory=lambda *args:Mock(metrics={},completed_input=None))
                    sessions.append(session)
                    session.world_cycle.begin_batch({'account':account['id'],'verified':True,'stage':'lobby','wings':30},30)
                first,second=sessions
                self.assertIsNot(first.world_cycle.runtime.controller.planner,second.world_cycle.runtime.controller.planner)
                self.assertNotEqual(first.world_cycle.task['batch_request']['id'],second.world_cycle.task['batch_request']['id'])
                first.pause('only_first_fault')
                self.assertFalse(stop.is_set());self.assertFalse(second.paused.is_set());self.assertTrue(second.world_cycle.active)
                self.assertIsNone(second.store.flag('account2','manual_pause'))
            finally:
                for session in sessions:session.world_cycle.journal.db.close();session.store.db.close()

    def test_device_frame_age_bound_is_local_and_still_rejects_expired_frames(self):
        facts={'account':'account1','verified':True,'match_id':'m','stage':'turn','stage_id':'turn1',
               'own_turn':True,'actor_id':'actor','captured_at':.3,'size':[1000,562],
               'controls':{'skill':{'1':[750,500]}}}
        tap=Mock(return_value=True)
        local=GuardedDispatcher(lambda:facts,tap,lambda:.8,lambda:False,max_frame_age=.75)
        self.assertTrue(local(Action('skill',1,'action'),facts))
        strict=GuardedDispatcher(lambda:facts,tap,lambda:.8,lambda:False)
        self.assertFalse(strict(Action('skill',1,'action'),facts))
        facts['captured_at']=0
        self.assertFalse(local(Action('skill',1,'action'),facts))

if __name__=='__main__':unittest.main()
