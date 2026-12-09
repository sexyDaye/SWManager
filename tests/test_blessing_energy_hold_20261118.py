"""A normal energy hold must not cancel explicit blessing navigation."""
import time,unittest
from types import SimpleNamespace
from unittest.mock import Mock
import test_safety as fixture
from swmanager import blessing_mode as b
from swmanager.vision import Observation
from swmanager.dungeons import transition
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

class BlessingEntry(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def worker(self,account,target):
        w,adb,rec=self.f.worker(account)
        w.cfg['recharge_min_crystals']=2000;rec.profile['size']=[32,32]
        rec.navigation=SimpleNamespace(specs={'registered':True})
        for name in ('open_repeat','select_battle_facility','open_active_battle','return_home_map',
                     'close_magic_shop','cancel_preparation','close_map_list','open_cairos',
                     'choose_dragon','choose_giant','choose_death','choose_hard','set_repeat_30',
                     'start','stop_battle','confirm_stop_battle','select_dungeon'):
            rec.profile['actions'][name]=[4,5]
        w.arena_cycle.enter_energy_hold('insufficient_crystals');w.arena_cycle.mark_hold_settled()
        w.arena_cycle.next_probe=1e12
        rec.observation=Observation('dungeon_home',{'menu':'repeat','energy':40,'wings':0,
                                                'arena_layout':'arena_home_repeat'},{})
        cb=Mock();w.start_remote('blessing-test-'+account,'blessing:'+target,cb)
        return w,adb,rec,cb

    def test_actual_admission_and_worker_tick_preserve_low_energy_request_all_accounts_targets(self):
        for n in range(1,4):
            for target in ('death','dragon','giant'):
                w,adb,rec,cb=self.worker(f'account{n}-{target}',target)
                w._tick(10);w._tick(12)
                self.assertFalse(cb.called)
                self.assertEqual(w.remote_ticket['action'],'dungeon:'+target)
                self.assertEqual(w.store.flag(w.id,'dungeon_change_pending'),target)
                self.assertEqual(w.last_action,'open_repeat')
                self.assertEqual(len(adb.taps),1)
                self.assertFalse(w.ameria_authorized())
                with self.assertRaisesRegex(ValueError,'잔량'):
                    w.check_charge({'energy':40,'balance':9999,'product':'III','gain':300,'price':90})

    def test_restart_recovery_starts_once_to_expose_counter_without_purchase_permission(self):
        for target in ('death','dragon','giant'):
            w,adb,rec,cb=self.worker(target,target)
            w.remote_ticket['initial']=True
            prep=Observation('restart',{'dungeon':target,'difficulty':'hard','repeat':'30','energy':40},{})
            self.assertFalse(w.hold_blocks_restart(prep))
            self.assertEqual(transition(w,prep)[0],'start')
            with self.assertRaisesRegex(ValueError,'잔량'):
                w.check_charge({'energy':40,'balance':9999,'product':'III','gain':300,'price':90})
            w.remote_ticket['phase']='started'
            self.assertEqual(transition(w,prep),('wait',None))
            prep.facts['ameria_remaining']=140;b.observe(w,prep)
            self.assertEqual(transition(w,prep)[0],'start')
            self.assertIsNone(w.arena_cycle.energy_hold)
            self.assertTrue(w.crystal_blocked)

    def test_every_target_shortage_uses_blessing_route_and_restores_normal_floor_at_zero(self):
        for n in range(1,4):
            for target in ('death','dragon','giant'):
                w,adb,rec,cb=self.worker(f'shortage{n}-{target}',target)
                w.arena_cycle.energy_return=True
                o=Observation('dungeon_energy_notice',{'dungeon':target,'difficulty':'hard',
                    'ameria_remaining':100,'charge_shop_xy':[400,300],'arena_xy':[900,80]}, {})
                b.observe(w,o);self.assertFalse(w.arena_cycle.energy_return)
                w.streak=2;w.arena_cycle.tap=Mock(return_value=True)
                self.assertTrue(w.arena_cycle._tick(o,100))
                self.assertEqual(w.arena_cycle.tap.call_args.args[1],'charge_shop')
                w.check_charge({'energy':40,'balance':90,'product':'III','gain':300,'price':90})
                with self.assertRaises(ValueError):
                    w.check_charge({'energy':40,'balance':89,'product':'III','gain':300,'price':90})
                o.facts['ameria_remaining']=0;b.observe(w,o)
                self.assertFalse(w.ameria_authorized());self.assertFalse(b.entering(w))
                self.assertEqual(w.recharge_floor(),2000)
                self.assertEqual(w.activity.task['goal'],'ameria_complete')

    def test_saved_mode_preparation_recovers_without_new_channel_or_purchase_request(self):
        for n in range(1,4):
            for target in ('death','dragon','giant'):
                w,adb,rec,cb=self.worker(f'recovery{n}-{target}',target)
                w.remote_ticket=None;w.store.flag(w.id,'dungeon_change_pending',False)
                prep=Observation('restart',{'dungeon':target,'difficulty':'hard','repeat':'30'},{})
                self.assertIsNone(w.plan(prep))
                self.assertEqual(w.remote_ticket['action'],'dungeon:'+target)
                self.assertFalse(w.remote_ticket.get('channel_repeat'))
                self.assertEqual(transition(w,prep)[0],'start')
                w.remote_ticket['phase']='started'
                self.assertEqual(transition(w,prep),('wait',None))
                self.assertFalse(w.ameria_authorized());self.assertEqual(adb.taps,[])

    def test_completed_other_target_home_return_and_plain_mode_keep_hold(self):
        w,adb,rec,cb=self.worker('negative','death')
        home=rec.observation;w.streak=2
        for update in ({'phase':'completed'},{'phase':'settling'},{'target':'dragon'}):
            b.save(w,{'enabled':True,'phase':'running','target':'death',**update})
            self.assertFalse(b.entering(w))
        b.save(w,{'enabled':True,'phase':'running','target':'death'})
        w.remote_ticket['home_only']=True;self.assertFalse(b.entering(w))
        w.remote_ticket.pop('home_only');b.save(w,{})
        self.assertTrue(w.arena_cycle.tick(home,100))
        self.assertIsNone(w.remote_ticket);self.assertEqual(cb.call_args.args[1],'cancelled')

    def test_stop_and_unresolved_transaction_still_prevent_worker_inputs(self):
        for kind in ('pause','emergency','transaction'):
            w,adb,rec,cb=self.worker(kind,'death')
            if kind=='pause':w.paused.set()
            elif kind=='emergency':w.emergency.set()
            else:w.operation=w.store.begin(w.id,'purchase','pending',90,1,90)
            w._tick(10);w._tick(12)
            self.assertEqual(adb.taps,[])
            if kind=='emergency':w.emergency.clear()
