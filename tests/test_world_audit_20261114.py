"""Real timed-out enemy-skill HP evidence and bounded input regression."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import Mock,patch

import cv2
from PIL import Image
from rta_local.runner import PolicyAdapter,configure_local_frame_limits
from swmanager.skill_catalog import SkillPlanner
from swmanager.vision import Recognizer
from swmanager.world_arena import Action,Controller,catalog_decision
from swmanager.world_arena_live import WorldCycle,WorldVision
from swmanager.world_arena_runtime import GuardedDispatcher,LocalRunner

ROOT=Path(__file__).resolve().parents[1]
cv2.setNumThreads(1)


class AuditRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')
        cls.rec=Recognizer(ROOT/'profiles/account1.json')

    def adapter(self,account):
        profile=json.loads((ROOT/'profiles'/f'world-arena-{account}.json').read_text(encoding='utf-8'))
        c=Controller(account,profile['favorites'],planner=self.planner)
        a=PolicyAdapter(account,c,WorldVision(ROOT/'profiles',self.rec.energy_bank),profile,ROOT)
        a.combat=True
        return a,c

    def recorded_selected(self,account,mid,name):
        path=ROOT/'data-runtime/world-arena-evidence'/mid/name
        if not path.exists():self.skipTest('saved audit recording required')
        d=json.loads(path.read_text(encoding='utf-8'));f=d['frame'];selection=d['controller']['selection']
        a,c=self.adapter(account);c.budget.reserve(mid,30)
        c.data['selection']=copy.deepcopy(selection)
        c.data['acked'].append(selection['token']+':skill')
        a.turn_number=int(f['stage_id'].split(':')[1]);a.turn_actor=f['actor_id'];a.own_turn=True
        a.last_turn_timer=f['timer_evidence']['fill']
        a.panel.describe=Mock(return_value={'verified':True,'actor_com2us_id':f['actor_com2us_id'],
            'ready_skills':f['ready_skills'],'selected_skill':f['selected_skill'],
            'controls':f['controls']['skill']})
        a.targets.describe=Mock(return_value=[])
        with Image.open(path.with_suffix('.jpg')) as im:out=a.describe(im.convert('RGB'),1.0)
        return a,c,out,f

    def test_two_actual_selected_enemy_skills_dispatch_hp_target_before_clock_runs_out(self):
        cases=(('account2','09547eed333143beb783c1c47cad51ac','stall-1794630669259119300.json'),
               ('account3','cf6d3c4910f8485a8a38bac8a84c1a82','stall-1794636794004432300.json'))
        for account,mid,name in cases:
            with self.subTest(account=account):
                a,c,f,original=self.recorded_selected(account,mid,name)
                self.assertEqual(f['target_fallback'],'visible_enemy_hp')
                self.assertEqual(f['selected_skill'],original['selected_skill'])
                sid=c.data['selection']['skill_id']
                self.assertTrue(f['valid_skill_targets'][sid])
                tap=Mock(return_value=True);reports=[]
                dispatch=GuardedDispatcher(lambda:f,tap,lambda:1.0,lambda:False)
                runner=LocalRunner(c,dispatch,reports.append)
                action=runner.step(f,1.0)
                self.assertEqual(action.kind,'target')
                self.assertTrue(str(action.value).startswith('enemy:hp:'))
                tap.assert_called_once()
                self.assertEqual(c.data['selection']['slot'],original['selected_skill'])
                self.assertFalse(reports)
                # The archived old empty mask reproduces the missing target.
                self.assertIsNone(catalog_decision(self.planner,{**f,'valid_skill_targets':{sid:[]}},sid))

    def test_actual_hp_route_still_rejects_changed_slot_actor_identity_and_stale_pixels(self):
        a,c,f,_=self.recorded_selected('account2','09547eed333143beb783c1c47cad51ac','stall-1794630669259119300.json')
        target=next(iter(f['controls']['target']))
        planned={**f,'selected_skill_enemy':True}
        changes=({'selected_skill':1},{'selected_skill':None},{'actor_id':'other'},
                 {'captured_at':-.01},{'account':'account3'},
                 {'enemies':[{**u,'uid':'different'} for u in f['enemies']]},
                 {'controls':{'skill':f['controls']['skill'],'target':{}}})
        for change in changes:
            with self.subTest(change=list(change)):
                fresh={**f,**change};tap=Mock(return_value=True)
                guard=GuardedDispatcher(lambda:fresh,tap,lambda:1.,lambda:False,max_frame_age=1.)
                self.assertFalse(guard(Action('target',target,'guard-test'),planned))
                tap.assert_not_called()

    def test_unconfirmed_or_not_ready_higher_skill_keeps_empty_mask(self):
        for selected,enabled in ((None,True),(1,True),(2,False)):
            a,c,f,original=self.recorded_selected('account2','09547eed333143beb783c1c47cad51ac','stall-1794630669259119300.json')
            panel=a.panel.describe.return_value;panel['selected_skill']=selected
            sid=c.data['selection']['skill_id'];panel['ready_skills']=dict(panel['ready_skills']);panel['ready_skills'][str(sid)]=enabled
            # Recorded JSON keys are strings; both representations must agree.
            panel['ready_skills'][sid]=enabled
            with Image.open(ROOT/'data-runtime/world-arena-evidence/09547eed333143beb783c1c47cad51ac/stall-1794630669259119300.jpg') as im:
                result=a.describe(im.convert('RGB'),1.1)
            self.assertEqual(result['valid_skill_targets'],{sid:[]})

    def test_ally_skill_does_not_infer_enemy_hp_as_ally_targets(self):
        a,c,f,original=self.recorded_selected('account3','cf6d3c4910f8485a8a38bac8a84c1a82','stall-1794636794004432300.json')
        selection=c.data['selection'];selection.update(skill_id=1197,slot=3)
        panel=a.panel.describe.return_value
        panel.update(actor_com2us_id='18611',ready_skills={1187:True,1194:True,1197:True})
        a.turn_actor='18611'
        with Image.open(ROOT/'data-runtime/world-arena-evidence/cf6d3c4910f8485a8a38bac8a84c1a82/stall-1794636794004432300.jpg') as im:
            out=a.describe(im.convert('RGB'),1.1)
        self.assertEqual(out['valid_skill_targets'],{1197:[]})
        self.assertFalse(out['controls']['target'])

    def test_shared_one_second_primary_limit_preserves_strict_fresh_guard(self):
        for account in ('account1','account2','account3'):
            for age in (.8,1.0,1.01):
                with self.subTest(account=account,age=age):
                    c=Controller(account,list('abcdefghij'),planner=self.planner);c.budget.reserve('age-test',30)
                    sid=1010;c.data['selection']={'token':'age-test:turn:1','slot':2,'skill_id':sid,'reason':'fixture'}
                    c.data['acked'].append('age-test:turn:1:skill')
                    f={'account':account,'match_id':'age-test','stage':'turn','stage_id':'turn:1',
                       'verified':True,'captured_at':2.-age,'own_turn':True,'actor_id':'a','actor_com2us_id':14712,
                       'monster_identity_verified':True,'combat_state_verified':True,
                       'actor_state':{'id':'a','hp':1},'allies':[],
                       'enemies':[{'id':'e','hp':1,'affinity':'green'}],
                       'ready_skills':{1005:True,sid:True},'valid_skill_targets':{sid:['e']},
                       'selected_skill':2,'size':[1000,562],'controls':{'skill':{'1':[700,500],'2':[800,500]},'target':{'e':[100,100]}}}
                    fresh={**f,'captured_at':2.};tap=Mock(return_value=True);reports=[]
                    dispatch=GuardedDispatcher(lambda:fresh,tap,lambda:2.,lambda:False)
                    runner=LocalRunner(c,dispatch,reports.append);configure_local_frame_limits(runner)
                    action=runner.step(f,2.)
                    if age<=1.:
                        self.assertIsNotNone(action, (runner.metrics, getattr(dispatch,'last_rejection',None), catalog_decision(self.planner,f,sid)))
                        self.assertEqual(action.kind,'target');tap.assert_called_once()
                    else:self.assertIsNone(action);tap.assert_not_called()

    def test_stall_evidence_contains_actual_primary_age_without_new_capture(self):
        c=WorldCycle.__new__(WorldCycle);c.last_facts={'match_id':'m','captured_at':10.,'stage':'turn'}
        c.w=Mock();c.w.cfg={'data_dir':'not-written'};c.w.last_image=Image.new('RGB',(4,4));c.w.id='account1'
        c.runtime=Mock();c.runtime.MAX_FRAME_AGE=1.;c.runtime.controller.data={};c.task={};c.save=Mock()
        with patch('swmanager.world_arena_live.time.monotonic',return_value=10.81),patch('swmanager.world_arena_live.FRAME_POOL.submit') as save:
            c.on_stall({'reason':'stale_frame','stage':['m','turn','turn:1']})
        event=save.call_args.args[3]['event']
        self.assertEqual(event['primary_frame_age_seconds'],.81)
        self.assertEqual(event['primary_frame_age_limit'],1.)
        c.w.device.capture.assert_not_called()


if __name__=='__main__':unittest.main()
