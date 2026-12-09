import unittest,time
from types import SimpleNamespace
from unittest.mock import Mock
import test_safety
from swmanager import blessing_mode as b
from swmanager.vision import Observation
from swmanager.remote import parse_command
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

class BlessingMode(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_all_accounts_targets_charge_and_exhaustion(self):
        for account in ('account1','account2','account3'):
            for target in ('dragon','giant','death'):
                with self.subTest(account=account,target=target):
                    w,_,_=self.f.worker(account)
                    b.save(w,{'enabled':True,'target':target,'phase':'running'})
                    o=Observation('running',{'dungeon':target,'difficulty':'hard','ameria_remaining':50},{})
                    w.observe_ameria(o);self.assertTrue(w.ameria_authorized());self.assertEqual(w.recharge_floor(),90)
                    w.account['recharge']['enabled']=False
                    w.check_charge({'energy':10,'product':'III','gain':300,'price':90,'balance':90})
                    with self.assertRaises(ValueError):w.check_charge({'energy':10,'product':'III','gain':300,'price':90,'balance':89})
                    o.facts['ameria_remaining']=0;w.observe_ameria(o)
                    self.assertEqual(b.task(w)['phase'],'settling');self.assertFalse(w.ameria_authorized())
                    self.assertEqual(w.activity.task['goal'],'ameria_complete')
                    with self.assertRaises(ValueError):w.check_charge({'energy':10,'product':'III','gain':300,'price':90,'balance':9999})
    def test_complete_keeps_manager_active_and_accepts_dungeon_request(self):
        w=self.f.w;b.save(w,{'enabled':True,'target':'death','phase':'settling'})
        w.activity.task={'enabled':True,'goal':'ameria_complete','id':'complete','started':time.time()}
        w.activity.tick(Observation('dungeon_home',{'menu':'basic'},{}),20)
        self.assertTrue(b.idle(w));self.assertFalse(w.paused.is_set())
        w.rec.profile['size']=[32,32]
        w.rec.navigation=SimpleNamespace(specs={'registered':True})
        for name in ('open_repeat','select_battle_facility','open_active_battle','return_home_map',
                     'close_magic_shop','cancel_preparation','close_map_list','open_cairos',
                     'choose_dragon','choose_giant','choose_death','choose_hard','set_repeat_30','start',
                     'stop_battle','confirm_stop_battle','select_dungeon'):
            w.rec.profile['actions'][name]=[4,5]
        cb=Mock();w.start_remote('automatic','dungeon:dragon',cb)
        self.assertFalse(cb.called and cb.call_args.args[1]=='cancelled')
        self.assertTrue(w.remote_ticket or w.activity.active)
    def test_mode_is_opt_in_and_unread_zero_never_inferred(self):
        w=self.f.w;self.assertFalse(b.managed(w))
        b.save(w,{'enabled':True,'target':'giant','phase':'running'})
        b.observe(w,Observation('running',{'dungeon':'giant','difficulty':'hard'},{}))
        self.assertEqual(b.task(w)['phase'],'running');self.assertFalse(w.ameria_authorized())
        self.assertIsNone(w.plan(Observation('restart',{},{})))
    def test_channels_and_menu(self):
        for number in ('1','2','3'):
            for name,key in [('죽던','death'),('용던','dragon'),('거던','giant')]:
                self.assertEqual(parse_command(number+'번 아메리아 '+name+' 시작'),('account'+number,'blessing:'+key))
            menu=b.menu(number,self.f.w)
            from swmanager.channel_menu import actions
            self.assertEqual(len(actions(menu)),5)
        self.assertEqual(parse_command('3번 아메리아 모드 해제'),('account3','blessing:off'))
    def test_completed_worker_checks_arena_exploration_and_resumes_saved_dungeon(self):
        w=self.f.w;b.save(w,{'enabled':True,'target':'death','phase':'completed'})
        w.cfg['auto_initial_dragon']=True
        # User 2026-11-18: a COMPLETED blessing is ordinary idle management, so the
        # 100+ red-energy Ancient (Inferas) check runs too (nothing to start here).
        w.dimension_cycle.consider_auto=Mock(return_value=False)
        w.dimension_cycle.tick=Mock(return_value=False)
        w.arena_cycle.tick=Mock(return_value=False)
        w.exploration_cycle.tick=Mock(return_value=False)
        w.store.flag(w.id,'dungeon','death')
        for name in ('open_repeat','select_battle_facility','open_active_battle','return_home_map',
                     'close_magic_shop','cancel_preparation','close_map_list','open_cairos',
                     'choose_dragon','choose_hard','set_repeat_30','start'):
            w.rec.profile['actions'][name]=[4,5]
        w.rec.profile['size']=[32,32]
        w.rec.observation=Observation('dungeon_home',{'menu':'basic','energy':140}, {})
        w._tick(10);w._tick(12)
        w.arena_cycle.tick.assert_called();w.exploration_cycle.tick.assert_called()
        w.dimension_cycle.consider_auto.assert_called()
        self.assertEqual(w.remote_ticket['action'],'dungeon:death')
        self.assertTrue(w.remote_ticket['initial'])
        w.observe_ameria(w.rec.observation)
        self.assertIsNotNone(w.remote_ticket)
