import threading,unittest
from types import SimpleNamespace
from unittest.mock import Mock
import test_safety as fixture
from swmanager import rune_inventory as runes
from swmanager.control import resume_worker
from swmanager.vision import Observation
from swmanager.reports import readable_summary

class Recheck(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def worker(self,n):
        w,adb,rec=self.f.worker('account'+str(n));w.streak=2
        w.store.flag(w.id,runes.FLAG,{'enabled':True,'phase':'managed','since':100})
        return w,adb,rec
    def test_explicit_resume_all_accounts_permits_check_and_keeps_evidence_until_running(self):
        for n in range(1,4):
            w,adb,_=self.worker(n);w.pause('user_pause')
            m=SimpleNamespace(workers=[w],control_lock=threading.RLock(),emergency=w.emergency,cfg=w.cfg)
            resume_worker(m,w)
            t=runes.task(w);self.assertEqual(t['phase'],'checking');self.assertTrue(t['enabled']);self.assertFalse(runes.active(w))
            self.assertFalse(w.paused.is_set());self.assertEqual(adb.taps,[])
            runes.observe(w,Observation('dungeon_home',{'energy':210},{}),1)
            self.assertEqual(runes.task(w)['phase'],'checking')
            w.streak=2
            runes.observe(w,Observation('running',{'dungeon':'dragon','difficulty':'hard','battle_supported':True},{}),2)
            self.assertFalse(runes.task(w)['enabled']);self.assertEqual(runes.task(w)['phase'],'resumed')

    def test_full_again_rearms_hold_and_preserves_existing_sales_route_all_accounts(self):
        for n in range(1,4):
            w,_,_=self.worker(n);self.assertTrue(runes.request_recheck(w))
            w.activity.request=Mock()
            runes.observe(w,Observation('finished',{'rune_full':True},{}),2)
            self.assertTrue(runes.active(w));self.assertEqual(runes.task(w)['phase'],'settling')
            self.assertEqual(w.activity.request.call_args.args[1],runes.GOAL)
            self.assertFalse(runes.request_recheck(w)) # Resume while settling cannot bypass its sale.
            runes.observe(w,Observation('dungeon_home',{'energy':500},{}),3)
            self.assertEqual(runes.task(w)['phase'],'managed');self.assertTrue(runes.active(w))

    def test_stops_transactions_and_no_full_record_do_not_authorize_recheck(self):
        for case in ('manual','emergency','stop','operation','unresolved','settling','none','observe'):
            w,adb,_=self.worker(2)
            if case=='manual':w.store.flag(w.id,'manual_pause','user_pause')
            elif case=='emergency':w.emergency.set()
            elif case=='stop':w.stop.set()
            elif case=='operation':w.operation='op'
            elif case=='unresolved':w.store.unresolved=Mock(return_value=[('op','purchase','uncertain')])
            elif case=='settling':w.store.flag(w.id,runes.FLAG,{'enabled':True,'phase':'settling'})
            elif case=='none':w.store.flag(w.id,runes.FLAG,{})
            else:w.cfg['mode']='observe'
            before=runes.task(w);self.assertFalse(runes.request_recheck(w),case)
            self.assertEqual(runes.task(w),before);self.assertEqual(adb.taps,[])

    def test_unknown_or_unstable_or_unsupported_battle_never_confirms_space(self):
        for n in range(1,4):
            w,_,_=self.worker(n);runes.request_recheck(w)
            for o in (Observation('unknown',{},{}),Observation('sold',{},{}),Observation('running',{'dungeon':'dimension','battle_supported':False},{})):
                runes.observe(w,o,2);self.assertTrue(runes.task(w)['enabled'])
            w.streak=1;runes.observe(w,Observation('running',{'dungeon':'death','battle_supported':True},{}),3)
            self.assertTrue(runes.task(w)['enabled'])

    def test_existing_resume_energy_and_purchase_policies_are_not_modified(self):
        for n in range(1,4):
            w,_,_=self.worker(n);w.arena_cycle.enter_energy_hold('insufficient_crystals')
            before=w.recharge_floor();runes.request_recheck(w)
            for energy in (49,50,210):
                self.assertEqual(w.hold_blocks_restart(Observation('restart',{'energy':energy},{})),energy<50)
            self.assertEqual(w.recharge_floor(),before);self.assertEqual(w.store.usage(w.id,w.period()),(0,0))

    def test_reporting_distinguishes_historical_hold_and_recheck(self):
        w,_,_=self.worker(2)
        s={'id':w.id,'name':w.name,'state':'dungeon_home','recognition':{'facts':{}},'rune_inventory_hold':runes.task(w)}
        self.assertEqual(readable_summary(s)['title'],'룬 공간 대기')
        runes.request_recheck(w);s['rune_inventory_hold']=runes.task(w)
        self.assertEqual(readable_summary(s)['title'],'룬 공간 재확인')

class HourlyRecheck(unittest.TestCase):
    """2026-12-06 18:06 account2: a managed hold idled 6 hours after space came back."""
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def worker(self,n,seen_ago):
        import time
        w,adb,rec=self.f.worker('account'+str(n));w.streak=2
        now=time.time()
        w.store.flag(w.id,runes.FLAG,{'enabled':True,'phase':'managed','since':now-seen_ago,'full_seen_at':now-seen_ago})
        return w,adb
    def test_village_after_an_hour_rechecks_all_accounts(self):
        for n in range(1,4):
            w,adb=self.worker(n,3700)
            runes.observe(w,Observation('dungeon_home',{'energy':450},{}),1)
            t=runes.task(w);self.assertEqual(t['phase'],'checking',n);self.assertTrue(t['enabled']);self.assertIn('auto_recheck_at',t)
            self.assertEqual(adb.taps,[])
            runes.observe(w,Observation('finished',{'rune_full':True},{}),2)   # still full -> rearmed
            self.assertEqual(runes.task(w)['phase'],'settling')
    def test_not_before_an_hour_nor_when_stopped_or_disabled(self):
        w,_=self.worker(2,600)
        runes.observe(w,Observation('dungeon_home',{'energy':450},{}),1)
        self.assertEqual(runes.task(w)['phase'],'managed')
        for case in ('manual','unstable','disabled'):
            w,_=self.worker(2,3700)
            if case=='manual':w.store.flag(w.id,'manual_pause','user_pause')
            elif case=='unstable':w.streak=1
            else:w.cfg['rune_hold_auto_recheck_minutes']=0
            runes.observe(w,Observation('dungeon_home',{'energy':450},{}),1)
            self.assertEqual(runes.task(w)['phase'],'managed',case)
    def test_recent_recheck_waits_another_hour(self):
        import time
        w,_=self.worker(3,7200)
        t=runes.task(w);t['recheck_requested_at']=time.time()-300;w.store.flag(w.id,runes.FLAG,t)
        runes.observe(w,Observation('dungeon_home',{'energy':450},{}),1)
        self.assertEqual(runes.task(w)['phase'],'managed')

if __name__=='__main__':unittest.main()
