"""A changing battle background and normal defeats must not stop management."""
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
import test_safety as fixture
from swmanager.vision import Observation, Recognizer

ROOT=Path(__file__).resolve().parents[1]
CAPTURES=ROOT/'qa-native/darena-defeat-20261113'


class CapturedFrames(unittest.TestCase):
    def test_original_stopping_frame_and_defeat_are_recognized_for_all_profiles(self):
        for n in (1,2,3):
            with self.subTest(account=n):
                rec=Recognizer(ROOT/f'profiles/account{n}.json');rec.darena.enabled=True
                for frame,state,key,value in [('account1-paused.png','darena_battle','auto',True),
                                               ('account1-before.png','darena_result','victory',False)]:
                    with Image.open(CAPTURES/frame) as im:o=rec.recognize(im.convert('RGB'))
                    self.assertEqual(o.state,state);self.assertIs(o.facts[key],value)
                rec.darena.enabled=False
                with Image.open(CAPTURES/'account1-before.png') as im:
                    self.assertFalse(rec.recognize(im.convert('RGB')).state.startswith('darena_'))

    def test_symbol_fallback_distinguishes_play_pause_and_rejects_non_battle(self):
        rec=Recognizer(ROOT/'profiles/account1.json')
        vision=rec.darena
        with patch.object(vision,'score',return_value=.8):
            for name,expected in [('06-battle',False),('07-battle-auto',True)]:
                with Image.open(ROOT/'qa-native/dimension-arena-20261113'/f'{name}.png') as im:
                    self.assertIs(vision.battle_auto(im.convert('RGB').resize((1000,562))),expected)
            for frame in ('account1-before.png','account2-before.png','account3-before.png'):
                with Image.open(CAPTURES/frame) as im:
                    self.assertIsNone(vision.battle_auto(im.convert('RGB').resize((1000,562))))
            self.assertIsNone(vision.battle_auto(Image.new('RGB',(1000,562),'white')))
            self.assertIsNone(vision.battle_auto(Image.new('RGB',(1000,562),'black')))


class Recovery(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.c=self.w.dimension_arena

    def step(self,state,facts,now):
        self.w.streak=2
        o=Observation(state,facts,{})
        self.w.rec.observation=o
        return self.c.tick(o,now)

    def test_defeat_is_counted_once_then_next_battle_runs_for_every_account(self):
        battle_log=SimpleNamespace(battle=Mock())
        with patch('swmanager.battle_log.shared',return_value=battle_log):
            for n in (1,2,3):
                w,_,_=self.f.worker(f'account{n}');c=w.dimension_arena;done=Mock()
                c.request('defeat-'+str(n),done);c.task.update(in_battle=True,wings=2)
                w.streak=2
                def step(state,facts,now):
                    o=Observation(state,facts,{});w.rec.observation=o;w.streak=2;c.tick(o,now)
                for now in (2,4):step('darena_result',{'victory':False},now)
                self.assertEqual((c.task['fought'],c.task['wins']),(1,0))
                self.assertFalse(w.paused.is_set());self.assertFalse(done.called)
                step('darena_lobby',{'darena_wings':1},6)
                self.assertEqual(w.last_action,'darena_fight')
                step('darena_list',{},8)
                self.assertEqual(w.last_action,'darena_pick_left')
                step('darena_prep',{},10)
                self.assertEqual(w.last_action,'darena_start')
                self.assertTrue(c.task['in_battle'])
            self.assertEqual(battle_log.battle.call_count,3)
            self.assertTrue(all(call.args[2]=='defeat' for call in battle_log.battle.call_args_list))

    def test_last_wing_defeat_returns_home_and_succeeds(self):
        done=Mock();self.c.request('last',done);self.c.task['in_battle']=True
        with patch('swmanager.battle_log.shared',return_value=SimpleNamespace(battle=Mock())):
            self.step('darena_result',{'victory':False},2)
        self.step('darena_lobby',{'darena_wings':0},4)
        self.assertEqual(self.w.last_action,'darena_back')
        self.step('dungeon_home',{'menu':'basic'},6)
        self.assertFalse(self.c.active);self.assertFalse(self.w.paused.is_set())
        self.assertEqual(done.call_args.args[1],'succeeded')
        self.assertIn('1판 0승',done.call_args.args[2])

    def test_verified_battle_or_result_after_long_wait_does_not_timeout(self):
        for state in ('darena_battle','darena_result'):
            self.c.task={'enabled':True,'phase':'fight','progress_at':time.time()-2000,'in_battle':True}
            self.w.streak=1
            self.c.tick(Observation(state,{'auto':True,'victory':False},{}),0)
            self.assertTrue(self.c.active)
            with patch('swmanager.battle_log.shared',return_value=SimpleNamespace(battle=Mock())):
                self.step(state,{'auto':True,'victory':False},2)
            self.assertTrue(self.c.active);self.assertFalse(self.w.paused.is_set())
            self.assertLess(time.time()-self.c.task['progress_at'],5)

    def test_unknown_stall_is_still_bounded(self):
        self.c.request('stalled',Mock());self.c.task['progress_at']=time.time()-2000
        self.step('unknown',{},2)
        self.assertFalse(self.c.active)
        self.assertEqual(self.w.reason,'dimension_arena_unverified')

    def test_active_result_recovers_after_two_observations_without_restarting_job(self):
        self.c.request('same-job',Mock());self.c.task['in_battle']=True
        self.w.pause('unknown_screen_persisted');self.w.rec.darena=SimpleNamespace(enabled=False)
        self.w.rec.observation=Observation('darena_result',{'victory':False},{})
        self.w.next_recovery_check=0
        self.w.check_recovery(100)
        self.assertTrue(self.w.paused.is_set());self.assertTrue(self.w.rec.darena.enabled)
        self.w.check_recovery(101)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.c.task['id'],'same-job');self.assertTrue(self.c.task['in_battle'])

    def test_manual_emergency_and_unresolved_purchase_still_prevent_recovery(self):
        for guard in ('manual','emergency','purchase'):
            with self.subTest(guard=guard):
                self.c.task={'enabled':True,'phase':'fight','id':'same-job'}
                self.w.pause('unknown_screen_persisted')
                self.w.rec.observation=Observation('darena_result',{'victory':False},{})
                if guard=='manual':self.w.store.flag(self.w.id,'manual_pause','user_pause')
                if guard=='emergency':self.w.emergency.set()
                oid=self.w.store.begin(self.w.id,'purchase','session',90,1,90) if guard=='purchase' else None
                self.w.next_recovery_check=0;self.w.check_recovery(100);self.w.check_recovery(101)
                self.assertTrue(self.w.paused.is_set())
                self.w.store.flag(self.w.id,'manual_pause',False);self.w.emergency.clear()
                if oid:self.w.store.finish(oid,'cancelled')


class PersistedRequest(unittest.TestCase):
    def test_exact_dimension_job_reattaches_results_after_restart_without_starting_battle(self):
        import test_remote_and_images as remote_fixture
        from swmanager.remote import RemoteCommands
        f=remote_fixture.RemoteTests();f.setUp();self.addCleanup(f.doCleanups)
        c=f.commands;w=f.w
        c.handle('owner','1번 차원아레나')
        cid=c.db.execute('SELECT id FROM commands').fetchone()[0]
        c.db.execute("UPDATE commands SET status='running'")
        w.dimension_arena.task={'enabled':True,'id':cid,'in_battle':True,'phase':'fight'}
        restored=RemoteCommands(f.m,Path(f.f.temp.name)/'remote.db');self.addCleanup(restored.db.close)
        self.assertEqual(restored.db.execute('SELECT status FROM commands').fetchone(),('running',))
        self.assertEqual(w.dimension_arena.callback,restored.finish)
        self.assertTrue(w.dimension_arena.task['in_battle']);self.assertEqual(f.f.adb.taps,[])
        w.dimension_arena.finish('succeeded','패배 포함 정상 완료')
        self.assertEqual(restored.db.execute('SELECT status FROM commands').fetchone(),('succeeded',))
