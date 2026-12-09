"""Existing RTA evidence hands login ownership back without starting a match."""
import itertools,tempfile,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image
from swmanager.startup_login import run,screen
from swmanager.vision import Recognizer
from swmanager.world_arena_live import WorldVision

ROOT=Path(__file__).resolve().parents[1]

class ExistingWorldLobby(unittest.TestCase):
    def test_actual_world_lobby_all_accounts_and_sizes_has_no_input_or_rearm(self):
        image=Image.open(ROOT/'qa-native/world-boss-batch-20261118/rta-lobby-before.png').convert('RGB')
        with tempfile.TemporaryDirectory() as directory:
            for n in range(1,4):
                rec=Recognizer(ROOT/f'profiles/account{n}.json')
                world=SimpleNamespace(preflight_vision=None,observe_preflight=Mock(),request_start=Mock())
                w=SimpleNamespace(id=f'account{n}',account={},rec=rec,world_cycle=world,
                    control=threading.RLock(),daily_startup={'run_id':'test'},history=[])
                for size in ((1920,1080),(1280,720),(1000,562)):
                    im=image.resize(size,Image.Resampling.LANCZOS)
                    self.assertEqual(screen(w,im),{'state':'world_arena_lobby','existing_game':True})
                tap=Mock();transport=SimpleNamespace(connect=Mock(),capture=lambda:im,tap=tap)
                counter=itertools.count()
                with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
                    run(w,{'data_dir':directory},lambda:True,Mock(),SimpleNamespace(wait=lambda _:False),transport=transport)
                tap.assert_not_called();world.observe_preflight.assert_not_called();world.request_start.assert_not_called()
                self.assertEqual(w.state,'world_arena_lobby')

    def test_unknown_and_battle_stages_do_not_become_idle_lobby(self):
        for stage in ('unknown','wait','pick','battle','result'):
            w=SimpleNamespace(rec=SimpleNamespace(startup=SimpleNamespace(facts=lambda _:{})),
                world_cycle=SimpleNamespace(preflight_vision=SimpleNamespace(facts=lambda _:{'stage':stage})))
            self.assertEqual(screen(w,Image.new('RGB',(10,10))),{})

    def test_restored_boss_result_returns_without_login_tap_or_detector_leak(self):
        im=Image.open(ROOT/'qa-native/world-boss-20261117/boss-result-oxjeol.png').convert('RGB')
        for n in range(1,4):
            rec=Recognizer(ROOT/f'profiles/account{n}.json')
            w=SimpleNamespace(rec=rec,world_boss=SimpleNamespace(active=True))
            self.assertFalse(rec.world_boss.enabled)
            self.assertEqual(screen(w,im),{'state':'wb_result','existing_game':True})
            self.assertFalse(rec.world_boss.enabled)
            w.world_boss.active=False
            self.assertEqual(screen(w,im),{})
            w.activity=SimpleNamespace(active=True,task={'goal':'world_boss'})
            self.assertEqual(screen(w,im),{'state':'wb_result','existing_game':True})
            self.assertFalse(rec.world_boss.enabled)

    def test_notice_handoff_does_not_dispatch_or_change_world_task(self):
        for stage in ('support_notice','engraving_warning','spectator_notice'):
            task={'enabled':False,'phase':'request_waiting_wings','batch_request':{'limit':30}}
            world=SimpleNamespace(task=task,preflight_vision=SimpleNamespace(facts=lambda _:{'stage':stage}))
            w=SimpleNamespace(rec=SimpleNamespace(startup=SimpleNamespace(facts=lambda _:{})),world_cycle=world)
            self.assertEqual(screen(w,None),{'state':'world_arena_'+stage,'existing_game':True})
            self.assertEqual(task,{'enabled':False,'phase':'request_waiting_wings','batch_request':{'limit':30}})
