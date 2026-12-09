import unittest
from unittest.mock import Mock
from pathlib import Path
from swmanager.skill_catalog import SkillPlanner
from rta_local.policy import LocalController
from swmanager.vision import Observation
import test_safety

ROOT=Path(__file__).resolve().parents[1]

class Skills(unittest.TestCase):
    def test_ready_dragon_skill_survives_basic_fallback_for_every_account(self):
        planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')
        for account in ('account1','account2','account3'):
            for actor,basic,upper in (('16613',1086,1090),('16615',1088,1091)):
                for ready in (True,False):
                    c=LocalController(account,[actor]+list('abcdefghi'),planner=planner);c.budget.reserve('m',30)
                    f={'account':account,'verified':True,'captured_at':1.,'match_id':'m','stage':'turn','stage_id':'turn:1',
                       'own_turn':True,'actor_id':actor,'actor_com2us_id':actor,'actor_state':{'id':actor,'hp':.2},
                       'monster_identity_verified':True,'combat_state_verified':True,'allies':[],
                       'enemies':[{'id':'e','hp':.4}],'ready_skills':{basic:True,upper:ready},'force_basic_attack':True}
                    action=c.plan(f,1.)
                    self.assertEqual(action.kind,'skill')
                    self.assertEqual(action.value,2 if ready else 1,(account,actor,ready))

class TowerAndArena(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w

    def test_recorded_current_trial_auto_battle_is_recognized(self):
        from PIL import Image
        from swmanager.vision import Recognizer
        path=ROOT/'data-runtime/screens/a99f1bd10d1341dcaf98f7b6abeab9cb/ac87a80c682c45b1a9969732bb31eb2d.png'
        rec=Recognizer(ROOT/'profiles/account1.json')
        with Image.open(path) as image:
            for size in ((1920,1080),(1280,720),(1000,562)):
                self.assertEqual(rec.recognize(image.resize(size)).state,'tower_battle')

    def test_verified_tower_reward_precedes_background_dimension(self):
        w=self.w;w.dimension_cycle.task={'enabled':True,'phase':'running'}
        w.tower_cycle.task={'enabled':True,'mode':'normal','verified_mode':'normal','inflight':True,
            'batch_start':1,'batch_end':10,'cleared':{}}
        w.tower_cycle.tick=Mock(return_value=True);w.dimension_cycle.tick=Mock(return_value=True)
        w.rec.observation=Observation('tower_result',{'mode':'normal','cleared_floor':10,'result_verified':True},{})
        w._tick(10.)
        w.tower_cycle.tick.assert_called_once();w.dimension_cycle.tick.assert_not_called()

    def test_new_arena_at_verified_home_retires_pre_world_battle_context(self):
        a=self.w.arena_cycle;a.pending_start=True;a.prebattle_wings=9
        self.w.rec.observation=Observation('dungeon_home',{'wings':10,'menu':'basic'},{})
        a.start_request('new-request',lambda *args:None)
        self.assertFalse(a.pending_start);self.assertIsNone(a.prebattle_wings)

    def test_trial_loading_does_not_accumulate_background_dimension_timeout(self):
        w=self.w
        for account in ('account1','account2','account3'):
            w.id=account
            for state in ('unknown','loading','tower_battle'):
                with self.subTest(account=account,state=state):
                    w.dimension_cycle.task={'enabled':True,'phase':'running','unknown_since':1.}
                    w.tower_cycle.task={'enabled':True,'mode':'normal','verified_mode':'normal',
                        'background_dimension':True,'inflight':True,'batch_start':1,'batch_end':10,'cleared':{}}
                    w.tower_cycle.tick=Mock(return_value=True)
                    w.dimension_cycle.tick=Mock(return_value=True)
                    w.rec.observation=Observation(state,{}, {})
                    w._tick(500.)
                    w.tower_cycle.tick.assert_called_once()
                    w.dimension_cycle.tick.assert_not_called()
                    self.assertNotIn('unknown_since',w.dimension_cycle.task)

    def test_tower_request_preserves_background_inferas(self):
        w=self.w;w.dimension_cycle.task={'enabled':True,'phase':'running','started':123}
        w.start_remote('tower-request','tower:normal',lambda *args:None)
        self.assertTrue(w.tower_cycle.active)
        self.assertTrue(w.tower_cycle.task['background_dimension'])
        self.assertEqual(w.tower_cycle.task['phase'],'enter')
        self.assertTrue(w.dimension_cycle.active);self.assertEqual(w.dimension_cycle.task['started'],123)
