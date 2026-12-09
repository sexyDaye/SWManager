import threading,time,unittest
from types import SimpleNamespace
from unittest.mock import Mock
from swmanager import morning_routine as morning
from swmanager.vision import Observation
import test_daily_startup_20261117 as fixture

# 2026-12-04: the 2026-11-17 order (exploration -> death30 -> arena) was replaced by the user's
# game-start order (mailbox -> exploration request with one IV grant -> death30 -> batch end -> World Boss
# -> arena). The invariants of this file are kept; expectations follow the new order.
class Exploration:
    """Fake owner: the order files an exploration request; tick() stands in for request_tick."""
    def __init__(self,order):self.task={};self.order=order;self.req=None;self.callback=None;self.ticks=[]
    @property
    def active(self):return self.task.get('enabled',False)
    def save(self):pass
    def pending_request(self):return self.req
    def request(self,cid,callback,*,source):
        self.order.append('exploration');self.req={'id':cid,'source':source};self.callback=callback;return 'queued'
    def complete(self,status='succeeded',detail='탐색 8시간 시작'):
        req,self.req=self.req,None;self.callback(req['id'],status,detail)
    def tick(self,o,now):
        self.ticks.append(o.state)
        if self.req and o.state=='dungeon_home':self.task={'enabled':True,'request_id':self.req['id']};return True
        return self.active

class MorningOrder(unittest.TestCase):
    def worker(self,number):
        order=[];w=SimpleNamespace(id='account'+str(number),cfg={'stable_frames':2,'mode':'live'},store=fixture.MemoryStore(),
             paused=threading.Event(),emergency=threading.Event(),stop=threading.Event(),operation=None,
             remote_ticket=None,streak=2,world_cycle=SimpleNamespace(active=False,task={}),tower_cycle=SimpleNamespace(active=False),
             activity=SimpleNamespace(active=False,task={}),exploration_cycle=Exploration(order),
             account={'exploration':{'target':'chaos5'}},
             mailbox_cycle=SimpleNamespace(options={'enabled':False},task={}),
             world_boss=SimpleNamespace(active=False,daily=lambda:{'played':0},available_info=lambda:None))
        arena=SimpleNamespace(request=None,phase='',energy_hold=None,tap=Mock(return_value=True))
        arena.set_phase=lambda value:setattr(arena,'phase',value)
        def start_arena(cid,callback):order.append('arena');arena.request={'id':cid,'callback':callback}
        arena.start_request=Mock(side_effect=start_arena);w.arena_cycle=arena
        def start_remote(cid,action,callback):
            order.append('death' if action=='dungeon:death' else action)
            if action=='world_boss':callback(cid,'succeeded','월드보스 오늘 3/3회 · 완료 · 메인 복귀')
            else:w.remote_ticket={'id':cid,'action':action,'callback':callback}
        w.start_remote=Mock(side_effect=start_remote)
        w.finish_remote=lambda *args:setattr(w,'remote_ticket',None)
        morning.arm(w,'2026-11-17','run');return w,order

    def home(self,complete=False,energy=100,**more):return Observation('dungeon_home',{'menu':'repeat','energy':energy,'exploration_complete':complete,**more},{})
    def running(self,dungeon='death',total=30):return Observation('running',{'dungeon':dungeon,'difficulty':'hard','repeat':total,'battle_supported':True},{})
    def finished(self):return Observation('finished',{'dungeon':'death','difficulty':'hard','battle_supported':True},{})

    def to_exploration(self,w):
        morning.tick(w,self.home(),9)               # mailbox off -> exploration
        self.assertEqual(morning.task(w)['phase'],'exploration')

    def test_all_three_accounts_mailbox_exploration_death30_boss_arena(self):
        for number in (1,2,3):
            w,order=self.worker(number);self.to_exploration(w)
            morning.tick(w,self.home(complete=True),10)
            self.assertEqual(order,['exploration']);self.assertEqual(w.exploration_cycle.req['source'],'game_start')
            w.start_remote.assert_not_called();w.arena_cycle.start_request.assert_not_called()
            w.exploration_cycle.complete();w.exploration_cycle.task={}
            morning.tick(w,self.home(),11)
            self.assertEqual(morning.task(w)['phase'],'dungeon')
            morning.tick(w,self.home(),13)
            self.assertEqual(w.start_remote.call_args.args[1],'dungeon:death')
            morning.tick(w,self.home(),14);self.assertEqual(w.start_remote.call_count,1)
            w.remote_ticket=None
            morning.tick(w,self.running(),15,repeat_progress={'total':30})
            morning.tick(w,self.running(),16,repeat_progress={'total':30})
            self.assertEqual(morning.task(w)['phase'],'dungeon_wait')
            morning.tick(w,self.running(),17,repeat_progress={'total':30})   # batch still running: no boss
            self.assertEqual(order,['exploration','death'])
            morning.tick(w,self.finished(),18)                             # the 30-run batch ended
            self.assertEqual(order,['exploration','death','world_boss'])
            morning.tick(w,self.home(),19);self.assertEqual(morning.task(w)['phase'],'arena')
            morning.tick(w,self.home(),20)
            self.assertEqual(order,['exploration','death','world_boss','arena'])

    def test_cached_yesterday_running_timer_does_not_skip_morning_check(self):
        w,order=self.worker(1);self.to_exploration(w);w.exploration_cycle.task={'id':'yesterday','running':True,'finished':time.time()-3600}
        morning.tick(w,self.home(),10)
        self.assertEqual(order,['exploration']);self.assertEqual(morning.task(w)['phase'],'exploration')

    def test_complete_marker_prevents_advancing_with_stale_running_task(self):
        w,_=self.worker(1);self.to_exploration(w);ex=w.exploration_cycle
        ex.task={'id':'old','phase':'exit','running':True,'enabled':False,'finished':time.time()+1}
        morning.tick(w,self.home(complete=True),10)
        self.assertEqual(morning.task(w)['phase'],'exploration');w.start_remote.assert_not_called()

    def test_fresh_death_requires_thirty_not_ten_before_world_boss(self):
        w,_=self.worker(2);t=morning.task(w);t['phase']='dungeon';morning.save(w,t)
        w.remote_ticket={'id':'morning-2026-11-17-account2-death','action':'dungeon:death'}
        morning.tick(w,self.running(total=10),10,repeat_progress={'total':10})
        self.assertEqual(morning.task(w)['phase'],'dungeon');w.arena_cycle.start_request.assert_not_called()

    def test_stop_and_unresolved_transactions_never_send_commands(self):
        for number in (1,2,3):
            w,order=self.worker(number);w.store.flag(w.id,'manual_pause','global_emergency_stop')
            self.assertFalse(morning.tick(w,self.home(True),10));w.start_remote.assert_not_called()
            w.store.flag(w.id,'manual_pause',False);w.store.pending[w.id]=[('p','purchase','uncertain')]
            self.assertFalse(morning.tick(w,self.home(True),11));w.start_remote.assert_not_called()
            self.assertEqual(order,[])

    def test_manual_new_dungeon_or_arena_request_keeps_priority(self):
        w,order=self.worker(1);self.to_exploration(w);w.remote_ticket={'id':'user','action':'dungeon:giant'}
        self.assertFalse(morning.tick(w,self.home(True),10))
        w.remote_ticket=None;w.arena_cycle.request={'id':'user-arena'}
        self.assertFalse(morning.tick(w,self.home(True),11));self.assertEqual(order,[])

    def test_new_login_restarts_the_order_same_login_does_not(self):
        w,_=self.worker(1);t=morning.task(w);t['phase']='done';morning.save(w,t)
        morning.arm(w,'2026-11-17','run');self.assertEqual(morning.task(w)['phase'],'done')
        morning.arm(w,'2026-11-17','new-run');self.assertEqual(morning.task(w)['phase'],'mailbox')

    def test_verified_energy_hold_below_fifty_goes_to_world_boss_without_recharge(self):
        w,_=self.worker(3);t=morning.task(w);t['phase']='dungeon';morning.save(w,t);w.arena_cycle.energy_hold={'reason':'low_energy_without_recharge'}
        morning.tick(w,self.home(energy=49),10)
        self.assertEqual(morning.task(w)['phase'],'world_boss');w.start_remote.assert_not_called()

    def test_initial_dungeon_is_cancelled_only_before_it_started(self):
        w,_=self.worker(1);self.to_exploration(w);w.remote_ticket={'id':'initial','initial':True,'phase':'requested','action':'dungeon:dragon'}
        morning.tick(w,self.home(True),10)
        self.assertIsNone(w.remote_ticket);self.assertTrue(w.exploration_cycle.active)
        w,_=self.worker(2);self.to_exploration(w);w.remote_ticket={'id':'initial','initial':True,'phase':'running','action':'dungeon:dragon'}
        morning.tick(w,self.home(True),10);self.assertIsNotNone(w.remote_ticket)

    def test_running_repeat_is_left_to_the_exploration_request_fold_without_stopping_battle(self):
        w,_=self.worker(1);self.to_exploration(w)
        morning.tick(w,self.running('dragon'),10)
        self.assertEqual(w.exploration_cycle.ticks,['running']);self.assertEqual(w.exploration_cycle.req['source'],'game_start')
        w.start_remote.assert_not_called()

    def test_bobbing_home_metadata_does_not_prevent_exploration_intent(self):
        w,order=self.worker(1);w.streak=1;w.cfg['paired_frame_confirmation']=True;self.to_exploration(w)
        morning.tick(w,self.home(True),10)
        self.assertEqual(order,['exploration'])

    def test_semantic_death_proof_ignores_resource_annotation_flicker(self):
        w,_=self.worker(1);w.streak=1;w.cfg['paired_frame_confirmation']=True
        t=morning.task(w);t['phase']='dungeon';morning.save(w,t)
        w.remote_ticket={'id':'morning-2026-11-17-account1-death','action':'dungeon:death'}
        morning.tick(w,self.running(),10,repeat_progress={'total':30})
        self.assertEqual(morning.task(w)['phase'],'dungeon')
        morning.tick(w,self.running(),11,repeat_progress={'total':30})
        self.assertEqual(morning.task(w)['phase'],'dungeon_wait')

    def test_pending_charge_transition_finishes_before_arena_admission(self):
        w,_=self.worker(1);t=morning.task(w);t['phase']='arena';morning.save(w,t)
        w.expected={'charge_method','shop'}
        self.assertFalse(morning.tick(w,self.running(),10))
        w.arena_cycle.start_request.assert_not_called()

    def test_fresh_arena_admission_screen_change_does_not_pause_management(self):
        w,_=self.worker(1);t=morning.task(w);t['phase']='arena';morning.save(w,t)
        w.arena_cycle.start_request.side_effect=ValueError('날개소모를 시작할 게임 화면 확인이 필요합니다')
        self.assertFalse(morning.tick(w,self.running(),10))
        self.assertFalse(w.paused.is_set());self.assertEqual(morning.task(w)['phase'],'arena')
        t=morning.task(w);t['arena_retry_at']=0;morning.save(w,t)
        morning.tick(w,self.running(),11);self.assertEqual(w.arena_cycle.start_request.call_count,2)

class VerifiedFold(unittest.TestCase):
    def setUp(self):
        import test_safety
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.cfg['paired_frame_confirmation']=True;self.w.streak=1

    def observation(self,**extra):
        return Observation('running',{'dungeon':'death','difficulty':'hard','battle_supported':True,**extra},{})

    def test_only_resource_difference_allows_fresh_verified_fold(self):
        before=self.observation(energy='100',ameria_remaining=20)
        self.w.rec.observation=self.observation(energy='99')
        self.assertTrue(self.w.arena_cycle.tap(before,'arena_peek',[934,81],10))
        self.assertEqual(len(self.f.adb.taps),1)

    def test_different_fresh_battle_cannot_be_folded_with_old_proof(self):
        before=self.observation();self.w.rec.observation=self.observation(dungeon='dragon')
        self.assertFalse(self.w.arena_cycle.tap(before,'arena_peek',[934,81],10))
        self.assertFalse(self.f.adb.taps)
