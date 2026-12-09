"""A normal manager launch prepares every enabled device outside morning hours."""
import unittest
import threading
from types import SimpleNamespace
from pathlib import Path
from PIL import Image,ImageDraw
from datetime import datetime
from unittest.mock import patch
import test_daily_startup_20261117 as fixture
from swmanager.daily_startup import KST
from swmanager.vision import Recognizer,Observation
from swmanager.dungeons import transition
import test_safety as safety

ROOT=Path(__file__).resolve().parents[1]

class ManagerLaunch(unittest.TestCase):
    def setUp(self):
        self.base=fixture.DailyStartupTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.s=self.base.service;self.threads=[]
        rows=self.threads
        class Thread:
            def __init__(self,*,target,args=(),name='',**kw):self.target=target;self.args=args;self.name=name;self.started=False;rows.append(self)
            def is_alive(self):return self.started
            def start(self):
                self.started=True
                if self.name.startswith('morning-'):self.target(*self.args)
        p=patch('swmanager.daily_startup.threading',SimpleNamespace(Thread=Thread,Event=threading.Event,RLock=threading.RLock));p.start();self.addCleanup(p.stop)

    def test_night_gui_start_rechecks_all_three_even_after_same_day_success(self):
        for w in self.base.workers:w.daily_startup={'day':'2026-11-17','phase':'managed','attempt':3}
        self.s.start()
        self.assertEqual(self.s.manual,{'account1','account2','account3'})
        self.s.scan(datetime(2026,11,17,22,35,tzinfo=KST))
        self.assertEqual(self.base.launcher.prepare_android.call_count,3)
        self.assertEqual(self.base.launcher.open_game.call_count,3)
        self.assertTrue(all(w.daily_startup['phase']=='game_wait' for w in self.base.workers))
        # One launch request, no repeated game-launch loop at night.
        self.s.scan(datetime(2026,11,17,22,36,tzinfo=KST))
        self.assertEqual(self.base.launcher.open_game.call_count,3)

    def test_start_is_idempotent_and_disabled_setting_never_requests(self):
        self.s.start();self.s.start()
        self.assertEqual(len([t for t in self.threads if t.name=='daily-startup']),1)
        self.s.manual.clear();self.s.settings['enabled']=False
        self.s.start();self.assertFalse(self.s.manual)
        other=fixture.DailyStartup(self.base.manager,launcher=self.base.launcher)
        other.settings['enabled']=False;other.start()
        self.assertFalse(other.manual)
        other.scan(datetime(2026,11,17,22,tzinfo=KST))
        self.base.launcher.prepare_android.assert_not_called()

    def test_launch_request_does_not_clear_any_manual_stop_or_transaction(self):
        for w,reason in zip(self.base.workers,['user_pause','global_emergency_stop',False]):
            self.base.store.flag(w.id,'manual_pause',reason)
        self.base.store.pending['account3']=[('purchase','purchase','uncertain')]
        self.s.start();self.s.scan(datetime(2026,11,17,22,tzinfo=KST))
        self.assertEqual(self.base.store.flag('account1','manual_pause'),'user_pause')
        self.assertEqual(self.base.store.flag('account2','manual_pause'),'global_emergency_stop')
        self.assertEqual(self.base.store.unresolved('account3'),[('purchase','purchase','uncertain')])
        self.assertTrue(all(w.daily_startup['phase']=='blocked' for w in self.base.workers))
        self.base.launcher.prepare_android.assert_not_called()

    def test_one_active_world_arena_does_not_block_other_devices(self):
        self.base.workers[1].world_cycle.active=True
        self.s.start();self.s.scan(datetime(2026,11,17,22,tzinfo=KST))
        self.assertEqual(self.base.workers[1].daily_startup['phase'],'blocked')
        self.assertEqual(self.base.launcher.open_game.call_count,2)

    def test_cold_game_extra_dungeon_unchecked_thirty_is_restored_for_all_accounts(self):
        before=Image.open(ROOT/'qa-native/manager-launch-startup-20261117/steel-ready10.png')
        checked=Image.open(ROOT/'qa-native/extra-dungeons-20261117/steel-hard-ready30.png')
        for n in range(1,4):
            r=Recognizer(ROOT/f'profiles/account{n}.json')
            for size in ((1920,1080),(1280,720),(1000,562)):
                o=r.recognize(before.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual((o.facts.get('dungeon'),o.facts.get('repeat')),('steel','10'))
                after=r.recognize(checked.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(after.facts.get('repeat'),'30')
            base=safety.SafetyTests();base.setUp();self.addCleanup(base.doCleanups);w=base.w
            for key in ('steel','punisher'):
                w.remote_ticket={'action':'dungeon:'+key,'phase':'selected'}
                w._repeat_box_at=-1e9
                o=Observation('dungeon_restart',dict(dungeon=key,difficulty='hard',floor=12,repeat='10'),{})
                self.assertEqual(transition(w,o)[0],'set_repeat_30')
                self.assertEqual(transition(w,o),('wait',None)) # Never toggle twice while the game is responding.
                o.facts['repeat']='30';self.assertEqual(transition(w,o)[0],'start')

if __name__=='__main__':unittest.main()
