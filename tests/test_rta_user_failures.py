"""Native recordings + user screenshots for the six reported gameplay failures."""
import json,time,unittest,cv2
from pathlib import Path
from PIL import Image
from unittest.mock import Mock
from swmanager.world_arena import Action
from swmanager.world_arena_runtime import LocalRunner
from swmanager.skill_catalog import SkillPlanner,UnitState
from swmanager.world_arena_live import WorldVision
from swmanager.vision import Recognizer
from rta_local.runner import PolicyAdapter
from rta_local.policy import LocalController,target_order

ROOT=Path(__file__).resolve().parents[1]
FIX=ROOT/'evidence/rta-user-failures-20261103'

class NativeDraftFailures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cv2.setNumThreads(1);cls.profile=json.loads((ROOT/'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        # 2026-11-24 pool change: replay with the roster these frames were recorded with.
        from tests.recorded_roster import recorded_account2;cls.profile=recorded_account2(cls.profile)
        cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')
        cls.rec=Recognizer(ROOT/'profiles/account2.json')
    def adapter(self):
        c=LocalController('account2',self.profile['favorites'],planner=self.planner);c.budget.reserve('replay',30)
        a=PolicyAdapter('account2',c,WorldVision(ROOT/'profiles',self.rec.energy_bank),self.profile,ROOT)
        return c,a
    def frame(self,adapter,name):return adapter.describe(Image.open(FIX/name).convert('RGB'),time.monotonic())

    def test_second_picker_requires_two_and_selected_first_is_acknowledged(self):
        c,a=self.adapter();initial=self.frame(a,'native-0006.jpg')
        self.assertTrue(initial['verified']);self.assertEqual(initial['pick_count'],2)
        selected=self.frame(a,'native-stall-1793714590155781200.jpg')
        self.assertEqual(selected['tentative'],['15712']);self.assertEqual(selected['pick_count'],2)
        self.assertTrue(LocalRunner.accepted(Action('pick','15712','selection'),selected,LocalRunner.key(initial)))
        action=c.plan(selected,time.monotonic())
        self.assertEqual(action.kind,'pick');self.assertNotEqual(action.value,'15712')
        self.assertIn(action.value,selected['controls']['pick'])

    def test_next_pair_is_not_mistaken_for_one_pick_or_a_finished_request(self):
        c,a=self.adapter();f=self.frame(a,'native-0009.jpg')
        self.assertTrue(f['verified']);self.assertEqual(set(f['own']),{'15712','13812'})
        self.assertEqual(f['pick_count'],2);self.assertFalse(f['tentative'])
        self.assertEqual(c.plan(f,time.monotonic()).kind,'pick')

    def test_first_picker_last_pair_acknowledges_glowing_fire_striker_and_picks_the_other_slot(self):
        c,a=self.adapter();self.frame(a,'first-0011.jpg')
        f=self.frame(a,'first-stall-1793717763850125600.jpg')
        self.assertEqual(f['pick_count'],2);self.assertIn('31112',f['tentative'])
        self.assertTrue(LocalRunner.accepted(Action('pick','31112','token'),f,LocalRunner.key(f)))
        choice=c.plan(f,f['captured_at']+.1)
        self.assertEqual(choice.kind,'pick');self.assertNotEqual(choice.value,'31112')

    def test_first_picker_five_locked_slots_allow_ban_and_read_banned_juno_for_leader(self):
        c,a=self.adapter();ban=self.frame(a,'first-0014.jpg')
        self.assertTrue(ban['verified']);self.assertEqual(len(ban['opponent']),5)
        self.assertEqual(c.plan(ban,ban['captured_at']+.1).kind,'ban')
        c.data['pending_action']=None
        leader=self.frame(a,'first-0016.jpg')
        self.assertTrue(leader['verified']);self.assertEqual(len(leader['remaining']),4)
        self.assertNotIn('15712',leader['remaining'])
        choice=c.plan(leader,leader['captured_at']+.1)
        self.assertEqual((choice.kind,choice.value),('leader','13812'))

    def test_checked_tile_does_not_authorize_a_disabled_confirm_button(self):
        c,a=self.adapter();f=self.frame(a,'first-0004.jpg')
        self.assertFalse(f['confirm_enabled'])
        action=c.plan(f,f['captured_at']+.1)
        self.assertNotEqual(getattr(action,'kind',None),'confirm_pick')

    def test_unselected_blond_hair_is_not_a_check_and_first_input_is_a_pick_for_both_accounts(self):
        for account in ['account1','account2']:
            profile=json.loads((ROOT/f'profiles/rta-local-{account}.json').read_text(encoding='utf8'))
            if account=='account2':
                from tests.recorded_roster import recorded_account2;profile=recorded_account2(profile)
            c=LocalController(account,profile['favorites'],planner=self.planner);c.budget.reserve('replay',30)
            a=PolicyAdapter(account,c,WorldVision(ROOT/'profiles',self.rec.energy_bank),profile,ROOT)
            f=self.frame(a,account+'-hair-negative.jpg')
            self.assertTrue(f['verified']);self.assertEqual(f['tentative'],[])
            self.assertEqual(c.plan(f,f['captured_at']+.1).kind,'pick')

    def test_pair_confirmation_waits_for_both_real_tentative_ids(self):
        c,a=self.adapter();f=self.frame(a,'native-0006.jpg')
        pair={**f,'tentative':['15712','13812'],'pick_count':2,'confirm_enabled':True}
        self.assertEqual(c.plan(pair,time.monotonic()).kind,'confirm_pick')

    def test_last_single_pick_and_enabled_confirm_are_read_from_native_frame(self):
        c,a=self.adapter();f=self.frame(a,'native-0016.jpg')
        self.assertTrue(f['verified']);self.assertEqual(f['pick_count'],1)
        self.assertEqual(f['tentative'],['19212']);self.assertTrue(f['confirm_enabled'])
        self.assertEqual(c.plan(f,f['captured_at']+.1).kind,'confirm_pick')

    def test_all_five_dim_own_slots_and_five_opponent_slots_enable_ban(self):
        c,a=self.adapter();f=self.frame(a,'native-0018.jpg')
        self.assertEqual(f['stage'],'ban');self.assertTrue(f['verified'])
        self.assertEqual(len(f['opponent']),5)
        action=c.plan(f,f['captured_at']+.1);self.assertEqual(action.kind,'ban')
        self.assertIn(action.value,f['controls']['ban'])
        c.data['pending_action']=None
        confirmed={**f,'selected_ban':action.value,'confirm_enabled':True}
        self.assertEqual(c.plan(confirmed,confirmed['captured_at']+.2).kind,'confirm_ban')

    def test_ban_ring_reconciles_to_four_and_selects_33_percent_speed_leader(self):
        c,a=self.adapter();self.frame(a,'native-0018.jpg');f=self.frame(a,'native-0019.jpg')
        self.assertTrue(f['verified']);self.assertEqual(len(f['remaining']),4)
        self.assertNotIn('23115',f['remaining'])
        choice=c.plan(f,time.monotonic());self.assertEqual((choice.kind,choice.value),('leader','13812'))

    def test_user_selected_leader_is_observed_and_confirmation_is_sent(self):
        c,a=self.adapter();self.frame(a,'ban.png');f=self.frame(a,'leader.png')
        self.assertTrue(f['verified']);self.assertEqual(f['selected_leader'],'13812');self.assertTrue(f['confirm_enabled'])
        self.assertEqual(c.plan(f,time.monotonic()).kind,'confirm_leader')

    def test_unknown_portrait_and_ordinary_arena_do_not_become_rta_draft(self):
        c,a=self.adapter();import numpy as np
        self.assertIsNone(a.identity(np.zeros((85,85,3),np.uint8))[0])
        f=self.frame(a,'../start-repair-20261103/account2.png')
        self.assertFalse(f['verified']);self.assertEqual(f['stage'],'unknown')

    def test_actual_combat_hp_reader_prefers_low_target_independent_of_element(self):
        c,a=self.adapter();image=Image.open(FIX/'combat-hp.png')
        enemies=a.target_status(image,a.targets.visible_enemy_health(image))
        self.assertGreaterEqual(len(enemies),2)
        units=[UnitState(u['id'],u['hp'],affinity='red' if u['hp']==min(x['hp'] for x in enemies) else 'green',debuffs=set(u.get('debuffs',[]))) for u in enemies]
        ordered=target_order(units)
        self.assertEqual(ordered[0].hp,min(u.hp for u in units))

    def test_hp_fallback_never_probes_a_different_enemy_after_uncertain_attack(self):
        c,a=self.adapter();runner=LocalRunner(c,Mock(return_value=True),Mock());runner.allow_target_probes=False
        action=Action('target','weak','attack');old=('replay','turn','turn:1')
        c.data['pending_action']={'kind':'target','value':'weak','token':'attack'}
        runner.pending=(action,10,old);runner.stage=old;runner.started=10;runner.last_progress=10
        f={'account':'account2','match_id':'replay','stage':'turn','stage_id':'turn:1','captured_at':10.6,'verified':True,
           'own_turn':True,'selected_skill':1,'target_fallback':'visible_enemy_hp',
           'controls':{'target':{'weak':[1,1],'healthy':[2,2]}}}
        runner.step(f,10.6)
        self.assertFalse(any(call.args[0].value=='healthy' for call in runner.dispatch.call_args_list))

if __name__=='__main__':unittest.main()
