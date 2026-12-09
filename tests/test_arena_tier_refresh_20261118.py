import time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image
from swmanager.arena_tier import read_lobby,record,label,style
from swmanager.vision import Observation
from swmanager import morning_routine as morning
import test_safety as safety
import test_daily_startup_20261117 as startup
import test_morning_order_20261117 as morning_fixture

ROOT=Path(__file__).resolve().parents[1];W=ROOT/'qa-native/arena-tier-refresh-20261118'

class TierRefresh(unittest.TestCase):
    def test_actual_existing_world_map_hands_back_to_its_management_owner(self):
        from swmanager.startup_login import screen
        from swmanager.vision import Recognizer
        im=Image.open(W/'existing-world-map.png')
        for n in range(1,4):
            w=SimpleNamespace(rec=Recognizer(ROOT/f'profiles/account{n}.json'))
            self.assertEqual(screen(w,im),{'state':'dungeon_map','existing_game':True})

    def test_startup_marks_verified_existing_routes_managed_for_all_accounts(self):
        base=startup.DailyStartupTests();base.setUp();self.addCleanup(base.doCleanups)
        for w in base.workers:
            for state in ('dungeon_map','dungeon_world','dungeon_list','dungeon_return','wb_lobby','wb_result'):
                w.daily_startup={'phase':'game_wait','game_wait_at':time.time()}
                w.state=state;w.frame={'state':state};w.last_image=object();w.last_image_seen=time.time();w.streak=2
                base.service.refresh(w);self.assertEqual(w.daily_startup['phase'],'managed')

    def test_real_promoted_lobby_while_match_list_is_open(self):
        im=Image.open(W/'account2-before.png')
        for size in ((1920,1080),(1280,720),(1000,562)):
            self.assertEqual(read_lobby(im.resize(size,Image.Resampling.LANCZOS)),(1313,237),size)

    def test_missing_ocr_row_is_retried_independently(self):
        with patch('swmanager.honor.HonorLedger.ocr',side_effect=[[1313,None],[237]]) as ocr:
            self.assertEqual(read_lobby(Image.new('RGB',(1920,1080))),(1313,237))
        self.assertEqual([len(c.args[0]) for c in ocr.call_args_list],[2,1])

    def test_all_accounts_promote_demote_preserve_incomplete_and_reject_late_observation(self):
        store=startup.MemoryStore()
        for n in range(1,4):
            a='account'+str(n);gold=record(store,a,1296,341,observed_at=100)
            self.assertEqual(label(gold),'정복자★★★')
            self.assertEqual(record(store,a,1313,None,observed_at=200),gold)
            jade=record(store,a,1313,237,observed_at=201)
            self.assertEqual(label(jade),'심판자★★');self.assertEqual(style(jade)['main'],'#3fd6c8')
            self.assertNotEqual(style(gold)['main'],style(jade)['main'])
            self.assertEqual(record(store,a,1296,341,observed_at=199),jade)
            for values in ((None,237),(True,237),(1313,0),(6000,237),(1313,None)):
                self.assertEqual(record(store,a,*values,observed_at=202),jade)
            self.assertEqual(label(record(store,a,1299,237,observed_at=203)),'정복자★★★')

    def test_list_refresh_is_independent_of_medal_timer_for_every_account(self):
        for n in range(1,4):
            base=safety.SafetyTests();base.setUp();self.addCleanup(base.doCleanups);w,_,_=base.worker('account'+str(n))
            w.last_image=Image.new('RGB',(1920,1080));a=w.arena_cycle;a.medal_read_at=100
            for state in ('arena_match','arena_rivals'):
                a.tier_read_at=-1e9
                with patch('threading.Thread',side_effect=lambda *,target,**kw:SimpleNamespace(start=target)),patch('swmanager.arena_tier.read_lobby',return_value=(1313,237)) as read,patch('swmanager.honor.HonorLedger.ocr') as medals:
                    a.read_arena_medals(Observation(state,{},{}),101)
                    a.read_arena_medals(Observation(state,{},{}),102)
                    self.assertEqual(read.call_count,1);medals.assert_not_called()
                self.assertEqual(w.store.flag(w.id,'arena_tier')['tier'],'심판자')
                self.assertFalse(a._arena_read_busy)

class HeldMorning(unittest.TestCase):
    def test_initial_low_energy_cancel_retires_pending_marker_and_calls_completion(self):
        for n in range(1,4):
            base=safety.SafetyTests();base.setUp();self.addCleanup(base.doCleanups);w,_,r=base.worker('account'+str(n))
            w.cfg['arena_rivals_enabled']=True;w.crystal_blocked=True;w.streak=2;w.expected=None
            callback=Mock();w.remote_ticket=dict(id='morning-test-death',action='dungeon:death',initial=True,phase='requested',callback=callback)
            w.store.flag(w.id,'dungeon_change_pending','death')
            o=Observation('dungeon_home',dict(menu='repeat',arena_layout='arena_home_repeat',energy=13,wings=9,arena_action='arena_deselect',arena_xy=[200,400],deselect_xy=[200,400]),{})
            r.observation=o;w.arena_cycle.tick(o,100)
            self.assertIsNone(w.remote_ticket);self.assertFalse(w.store.flag(w.id,'dungeon_change_pending'))
            self.assertEqual(w.store.flag(w.id,'dungeon'),'death')
            self.assertEqual(callback.call_args.args[1],'cancelled');self.assertEqual(w.arena_cycle.phase,'drain')
            self.assertFalse(w.paused.is_set());self.assertFalse(w.store.unresolved(w.id))

    def worker(self,n):
        f=morning_fixture.MorningOrder();f.setUp() if hasattr(f,'setUp') else None
        self.addCleanup(f.doCleanups)
        w,order=f.worker(n);t=morning.task(w);t.update(phase='arena',dungeon_requested_at=1,dungeon_attempts=1);morning.save(w,t)
        w.expected=None;w.arena_cycle.energy_hold={'reason':'low_energy_without_recharge'}
        w.store.flag(w.id,'dungeon_change_pending','death')
        return w,f.home(energy=13,wings=9),order

    def test_recover_already_orphaned_morning_marker_and_start_arena_all_accounts(self):
        for n in range(1,4):
            w,o,order=self.worker(n)
            morning.tick(w,o,100)
            self.assertFalse(w.store.flag(w.id,'dungeon_change_pending'))
            self.assertEqual(w.store.flag(w.id,'dungeon'),'death')
            self.assertEqual(order,['arena']);self.assertEqual(morning.task(w)['dungeon_status'],'cancelled')

    def test_orphan_repair_preserves_user_work_stops_transactions_and_other_targets(self):
        for case in ('manual','emergency','purchase','explicit','active','other_target','unsettled','unstable'):
            w,o,_=self.worker(3)
            if case=='manual':w.store.flag(w.id,'manual_pause','user_pause')
            elif case=='emergency':w.emergency.set()
            elif case=='purchase':w.store.pending[w.id]=[('op','purchase','uncertain')]
            elif case=='explicit':w.remote_ticket={'id':'user','action':'dungeon:death'}
            elif case=='active':w.activity.active=True;w.activity.task={'id':'user'}
            elif case=='other_target':w.store.flag(w.id,'dungeon_change_pending','steel')
            elif case=='unsettled':w.expected={'sell_select'}
            else:w.streak=1
            before=w.store.flag(w.id,'dungeon_change_pending');morning.tick(w,o,100)
            self.assertEqual(w.store.flag(w.id,'dungeon_change_pending'),before,case)

if __name__=='__main__':unittest.main()
