import unittest
from tests import test_safety
from swmanager.vision import Observation

class SaleHomeRecovery(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.rec.profile['size']=[1000,562]
        self.w.rec.profile['actions']['open_repeat']=[460,514]
        self.oid=self.f.store.begin('a1','sale','old',0,1,150)
        self.w.operation=self.oid;self.w.recovering_sale=True

    def step(self,facts,now):
        self.w.streak=2;o=Observation('dungeon_home',facts,{})
        self.f.rec.observation=o;self.w.recover_sale_home(o,now)

    def test_known_facility_then_repeat_opens_without_financial_confirmation(self):
        self.step({'menu':'basic','facility_button':[528,324]},10)
        self.assertEqual(self.w.last_action,'recover_sale_select_facility')
        self.step({'menu':'repeat'},16)
        self.assertEqual(self.w.last_action,'recover_sale_open_repeat')
        self.assertEqual(len(self.f.adb.taps),2)
        self.assertEqual(self.f.store.unresolved('a1')[0][0],self.oid)

    def test_unknown_changed_frame_emergency_and_unrelated_purchase_block(self):
        self.step({},10);self.assertFalse(self.f.adb.taps)
        self.w.emergency.set();self.step({'facility_button':[528,324]},16)
        self.assertFalse(self.f.adb.taps);self.w.emergency.clear()
        self.f.rec.changed=Observation('unknown',{},{});self.f.rec.calls=1
        self.step({'facility_button':[528,324]},22);self.assertFalse(self.f.adb.taps)
        self.f.store.finish(self.oid,'confirmed')
        self.w.operation=self.f.store.begin('a1','purchase','other',90,1,90)
        self.step({'facility_button':[528,324]},28);self.assertFalse(self.f.adb.taps)

    def test_reopen_budget_persists_and_never_replays_sale(self):
        for now in (10,16,22):self.step({'facility_button':[528,324]},now)
        self.step({'facility_button':[528,324]},28)
        self.assertEqual(len(self.f.adb.taps),3)
        self.assertTrue(self.w.paused.is_set())
        self.assertTrue(self.f.store.unresolved('a1'))

    def test_later_battle_retires_old_sale_before_dimension_owner(self):
        for state in ('running','dimension_running'):
            if state=='dimension_running':
                self.oid=self.f.store.begin('a1','sale','next',0,1,150)
                self.w.operation=self.oid;self.w.recovering_sale=True
            self.w.dimension_cycle.task={'enabled':True,'phase':'exit_sale','regions':['inferath'],'index':0}
            o=Observation(state,{'energy':200},{})
            self.f.rec.observation=o;self.w.streak=2
            self.w.retire_recovered_sale(o)
            self.assertFalse(self.w.recovering_sale);self.assertIsNone(self.w.operation)
            self.assertFalse(self.f.store.unresolved('a1'))
            self.assertEqual(self.f.store.db.execute('SELECT status FROM operations WHERE id=?',(self.oid,)).fetchone()[0],'unverified')
        self.assertFalse(self.f.adb.taps)

    def test_new_rewards_changed_frame_and_purchase_do_not_retire_old_sale(self):
        for state in ('finished','sell_select','restart','unknown'):
            o=Observation(state,{},{});self.f.rec.observation=o;self.w.streak=2
            self.w.retire_recovered_sale(o);self.assertTrue(self.w.operation)
        self.f.rec.observation=Observation('unknown',{},{});self.w.streak=2
        self.w.retire_recovered_sale(Observation('running',{},{}));self.assertTrue(self.w.operation)

    def test_verified_normal_preparation_releases_stale_dimension_exit(self):
        self.f.store.finish(self.oid,'unverified');self.w.operation=None;self.w.recovering_sale=False
        self.w.expected=None;self.w.streak=2
        d=self.w.dimension_cycle;d.task={'enabled':True,'phase':'exit_sale','completed':{'inferath':30}}
        o=Observation('restart',{'dungeon':'dragon','difficulty':'hard','repeat':'30'},{})
        self.f.rec.observation=o
        self.assertFalse(d.tick(o,10));self.assertFalse(d.active)
        self.assertEqual(d.task['completed'],{'inferath':30})
        self.assertFalse(self.f.adb.taps)
