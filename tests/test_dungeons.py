import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image, ImageDraw
import test_safety as fixture
import test_remote_and_images as remote_fixture
from unittest.mock import patch
from swmanager.dungeons import Navigation, transition, menu
from swmanager.vision import Observation
from swmanager.remote import parse_command
from swmanager.channel_menu import actions

ROOT=Path(__file__).resolve().parents[1]
class DungeonTests(unittest.TestCase):
    def test_account3_recorded_giant_ready30_is_not_unknown(self):
        nav=Navigation(ROOT/'profiles')
        f=nav.facts(Image.open(ROOT/'qa-native/world-arena-20261031/account3-giant-ready30.jpg'))
        self.assertEqual((f.get('state'),f.get('dungeon'),f.get('difficulty'),f.get('repeat')),
                         ('dungeon_restart','giant','hard','30'))
    def test_requested_matching_running_thirty_is_kept(self):
        battle = Observation('running', {'dungeon': 'dragon', 'difficulty': 'hard'}, {})
        self.assertIsNone(transition(self.w, battle, repeat_progress={'count': 1, 'total': 30}))
        self.assertIsNone(self.w.remote_ticket)
        self.assertEqual(self.w.store.flag(self.w.id,'dungeon'),'dragon')

    def test_stale_or_unread_repeat_evidence_does_not_stop_same_dungeon(self):
        self.w.progress = {'count': 10, 'total': 30}
        self.w.store.flag(self.w.id, 'dungeon', 'dragon')
        battle = Observation('running', {'dungeon': 'dragon', 'difficulty': 'hard'}, {})
        for repeat in (None, {'count': 1, 'total': 30, 'source': 'building'}, {'count': 32, 'total': 30}):
            self.assertEqual(transition(self.w, battle, repeat_progress=repeat), ('wait', None))
        self.assertEqual(transition(self.w, Observation('running', {}, {}),
                                    repeat_progress={'count': 10, 'total': 30}), ('wait', None))
        self.assertEqual(transition(self.w, battle, repeat_progress={'count': 1, 'total': 10}),
                         ('stop_battle', {'dungeon_stop_confirm'}))
        self.assertEqual(transition(self.w, Observation('running', {'dungeon': 'giant', 'difficulty': 'hard'}, {}),
                                    repeat_progress={'count': 1, 'total': 30}),
                         ('stop_battle', {'dungeon_stop_confirm'}))
        self.assertIsNotNone(self.w.remote_ticket)
        self.assertEqual(self.f.adb.taps, [])

    def test_manager_and_kakao_same_running_death_30_are_adopted_without_stop(self):
        w, rec = self.w, self.w.rec
        rec.profile['size'] = [32, 32]
        for name in ('stop_battle', 'confirm_stop_battle', 'select_dungeon', 'open_cairos',
                     'choose_giant', 'choose_dragon', 'choose_death', 'choose_hard', 'set_repeat_30'):
            rec.profile['actions'][name] = [4, 5]
        rec.navigation = SimpleNamespace(specs={'registered': True})
        rec.read_progress = lambda image: {'count': 7, 'total': 30}
        rec.observation = Observation('running', {'dungeon': 'death', 'difficulty': 'hard',
                                                'battle_supported': True}, {})
        for channel_repeat in (False, True):
            w.remote_ticket = None
            completed = []
            w.start_remote('keep-death', 'dungeon:death', lambda *args: completed.append(args),
                           channel_repeat=channel_repeat)
            w.tick(1)
            w.tick(1.1)
            self.assertEqual(completed[0][1], 'succeeded')
            self.assertIsNone(w.remote_ticket)
            self.assertFalse(w.store.flag(w.id, 'dungeon_change_pending'))
        self.assertEqual(self.f.adb.taps, [])

    def test_native_death_repeat_title_requires_dungeon_and_hard_anchors(self):
        nav = Navigation(ROOT / 'profiles')
        frame = Image.open(ROOT / 'tests/fixtures/death-repeat-result.jpg').convert('RGB')
        for size in (frame.size, (1280, 720), (1000, 562)):
            facts = nav.battle_context(frame.resize(size, Image.Resampling.LANCZOS))
            self.assertEqual((facts.get('dungeon'), facts.get('difficulty'), facts.get('battle_supported')),
                             ('death', 'hard', True), size)
        normal = frame.resize((1000, 562), Image.Resampling.LANCZOS)
        title = next(t for t in nav.battle_titles if t.get('dungeon') == 'death')
        for anchor in title['anchors']:
            damaged = normal.copy()
            ImageDraw.Draw(damaged).rectangle(anchor['roi'], fill='black')
            self.assertNotEqual(nav.battle_context(damaged).get('dungeon'), 'death')
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w
        self.w.remote_ticket={'id':'x','action':'dungeon:dragon','phase':'requested','callback':lambda *a:None}
    def test_account_aliases_and_hard_only(self):
        for n in range(1,4):
            for text,key in [('거던','giant'),('용의 던전 심연 Hard 30회','dragon'),('죽던','death')]:
                self.assertEqual(parse_command(f'{n}번 {text} 변경'),('account'+str(n),'dungeon:'+key))
        for text in ['1번 용던 Normal 변경','1번 용던 10판','4번 거던']:
            with self.assertRaises(ValueError):parse_command(text)
        self.assertEqual(len(actions(menu('2'))),7)
    def test_return_home_stops_even_if_dragon_thirty_is_already_running(self):
        self.w.remote_ticket['home_only'] = True
        self.w.progress = {'count': 12, 'total': 30}
        battle = Observation('running', {'dungeon': 'dragon', 'difficulty': 'hard'}, {})
        self.assertEqual(transition(self.w, battle), ('stop_battle', {'dungeon_stop_confirm'}))
        self.w.remote_ticket['phase'] = 'stopping'
        self.assertEqual(transition(self.w, battle), ('wait', None))

    def test_stop_current_battle_then_wait_and_sale(self):
        self.assertEqual(transition(self.w,Observation('running',{},{}))[0],'stop_battle')
        self.assertEqual(transition(self.w,Observation('dungeon_stop_confirm',{'after_battle':True},{}))[0],'confirm_stop_battle')
        self.w.remote_ticket['phase']='stopping'
        self.assertEqual(transition(self.w,Observation('running',{},{})),('wait',None))
        self.assertIsNone(transition(self.w,Observation('finished',{},{})))
        self.w.expected={'finished_no_sale'}
        self.assertEqual(transition(self.w,Observation('finished',{},{}))[0],'select_dungeon')
    def test_retry_from_verified_stop_dialog_confirms_once(self):
        w=self.w;w.remote_ticket=None
        w.rec.profile['size']=[32,32]
        for name in ('stop_battle','confirm_stop_battle','select_dungeon','open_cairos','choose_giant',
                     'choose_dragon','choose_death','choose_hard','set_repeat_30'):
            w.rec.profile['actions'][name]=[4,5]
        w.rec.navigation=SimpleNamespace(specs={'registered':True})
        w.rec.observation=Observation('dungeon_stop_confirm',{'after_battle':True},{})
        w.start_remote('retry','dungeon:dragon',lambda *a:None)
        w.tick(0);w.tick(.1)
        self.assertEqual(w.last_action,'confirm_stop_battle')
        self.assertEqual(w.remote_ticket['phase'],'stopping')
        w.rec.observation=Observation('running',{},{});w.tick(1);w.tick(1.1)
        self.assertEqual(len(self.f.adb.taps),1)
    def test_locked_hard_never_falls_back(self):
        with self.assertRaisesRegex(ValueError,'dungeon_hard_locked'):
            transition(self.w,Observation('dungeon_list',{'dungeon':'dragon','hard_locked':True},{}))
        self.assertEqual(self.f.adb.taps,[])
    def test_wrong_target_or_unverified_repeat_never_starts(self):
        for facts in [{'dungeon':'giant','difficulty':'hard','repeat':'30'},
                      {'dungeon':'dragon','difficulty':'normal','repeat':'30'},
                      {'dungeon':'dragon','difficulty':'hard'}]:
            with self.assertRaises(ValueError):transition(self.w,Observation('dungeon_restart',facts,{}))
        self.assertEqual(transition(self.w,Observation('dungeon_restart',{'dungeon':'dragon','difficulty':'hard','repeat':'10'},{}))[0],'set_repeat_30')
    def test_persistent_interrupted_change_resumes_verified_navigation(self):
        self.w.store.flag(self.w.id,'dungeon_change_pending','dragon')
        self.w.paused.set()
        self.w.remote_ticket=None
        self.w.resume()
        self.assertEqual(self.w.remote_ticket['action'],'dungeon:dragon')
        self.assertEqual(self.w.remote_ticket['phase'],'requested')
        self.assertEqual(self.f.adb.taps,[])
        self.w.remote_ticket['phase']='started'
        transition(self.w,Observation('running',{},{}))
        self.assertEqual(self.w.store.flag(self.w.id,'dungeon'),'dragon')
        self.assertFalse(self.w.store.flag(self.w.id,'dungeon_change_pending'))
    def test_real_navigation_frames_and_locked_hard_at_resize(self):
        nav=Navigation(ROOT/'profiles')
        cases={'world':('dungeon_world',None),'list_giant':('dungeon_list','giant'),
               'list_death':('dungeon_list','death'),'list_dragon_locked':('dungeon_list','dragon'),
               'restart_giant':('dungeon_restart','giant'),'restart_death':('dungeon_restart','death'),
               'list_dragon':('dungeon_list','dragon'),'restart_dragon':('dungeon_restart','dragon'),
               'restart_ten':('dungeon_restart','dragon'),
               'actual_list_dragon':('dungeon_list','dragon'),
               'actual_restart_death_ten':('dungeon_restart','death'),
               'stop':('dungeon_stop_confirm',None)}
        cases['actual_stop']=('dungeon_stop_confirm',None)
        cases['actual_world']=('dungeon_world',None)
        cases['actual_restart_dragon']=('dungeon_restart','dragon')
        cases['account1_dragon_restart']=('dungeon_restart','dragon')
        cases['account1_death_restart']=('dungeon_restart','death')
        cases['account1_death_clear']=('dungeon_restart','death')
        for source,(state,target) in cases.items():
            im=Image.open(ROOT/'profiles/templates/dungeon'/f'{source}.png').convert('RGB')
            for size in [im.size,(1920,1080),(1280,720)]:
                facts=nav.facts(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(facts.get('state'),state,(source,size,facts))
                if target:self.assertEqual(facts['dungeon'],target)
                if source=='list_dragon_locked':self.assertTrue(facts['hard_locked'])
        self.assertEqual(nav.facts(Image.new('RGB',(1920,1080))),{})
    def test_normal_label_is_not_hard_and_blank_level_is_not_75(self):
        nav=Navigation(ROOT/'profiles')
        im=Image.open(ROOT/'profiles/templates/dungeon/list_giant.png').convert('RGB').resize((1000,562))
        im.paste(im.crop((525,362,634,390)),(525,452))
        self.assertFalse(nav.facts(im).get('hard_visible'))
        im=Image.open(ROOT/'profiles/templates/dungeon/restart_giant.png').convert('RGB').resize((1000,562))
        im.paste((60,30,50),(773,240,810,274))
        im.paste((60,30,50),(350,0,650,35))
        self.assertEqual(nav.facts(im),{})

    def test_animation_can_hide_level_when_hard_title_and_boss_agree(self):
        nav=Navigation(ROOT/'profiles')
        im=Image.open(ROOT/'profiles/templates/dungeon/restart_dragon.png').convert('RGB').resize((1000,562))
        im.paste((60,30,50),(773,240,810,274))
        self.assertEqual(nav.facts(im).get('dungeon'),'dragon')
        # A Dragon title combined with a Giant portrait is never trusted.
        giant=Image.open(ROOT/'profiles/templates/dungeon/restart_giant.png').convert('RGB').resize((1000,562))
        im.paste(giant.crop((697,171,809,246)),(697,171))
        self.assertEqual(nav.facts(im),{})
        im=Image.open(ROOT/'profiles/templates/dungeon/restart_dragon.png').convert('RGB').resize((1000,562))
        im.paste((60,30,50),(350,0,650,35))
        self.assertEqual(nav.facts(im),{})  # Boss level alone cannot prove Hard.

    def test_unverified_restart_cannot_cycle_pause_and_recovery(self):
        w=self.w;w.remote_ticket=None
        w.rec.profile['dungeon_navigation']=True
        w.rec.observation=Observation('restart',{'repeat':'30'},{})
        w.tick(0);w.tick(10)
        self.assertTrue(w.paused.is_set())
        self.assertEqual(w.reason,'dungeon_target_unverified')
        w.next_recovery_check=0
        for now in (80,160,240):w.check_recovery(now)
        self.assertTrue(w.paused.is_set())
        self.assertEqual(self.f.adb.taps,[])
        w.rec.observation=Observation('restart',{'repeat':'30','difficulty':'hard','dungeon':'dragon'},{})
        w.check_recovery(320);w.check_recovery(400)
        self.assertFalse(w.paused.is_set())

    def test_all_accounts_and_every_directed_dungeon_pair(self):
        aliases={'giant':'거던','dragon':'용던','death':'죽던'}
        for number in (1,2,3):
            for source in aliases:
                for target in aliases:
                    with self.subTest(account=number,source=source,target=target):
                        command=f'{number}번 {aliases[source]}에서 {aliases[target]} 변경'
                        self.assertEqual(parse_command(command),(f'account{number}',f'dungeon:{target}'))
                        self.w.remote_ticket={'action':'dungeon:'+target,'phase':'requested'}
                        action=transition(self.w,Observation('dungeon_list',{'dungeon':source,
                            'hard_visible':True,'hard_unlocked':True},{}))[0]
                        self.assertEqual(action,'choose_hard' if source==target else 'choose_'+target)
                        self.assertEqual(transition(self.w,Observation('dungeon_restart',
                            {'dungeon':target,'difficulty':'hard','repeat':'30'},{}))[0],'start')
                        if source!=target:
                            with self.assertRaisesRegex(ValueError,'dungeon_target_unverified'):
                                transition(self.w,Observation('dungeon_restart',
                                    {'dungeon':source,'difficulty':'hard','repeat':'30'},{}))
            replies=menu(str(number))['template']['outputs'][0]['textCard']['buttons']
            self.assertEqual({parse_command(r['messageText'])[0] for r in replies},{f'account{number}'})

    def test_worker_entire_switch_uses_existing_sale_and_fresh_input_pipeline(self):
        self.w.remote_ticket=None
        rec=self.w.rec
        rec.profile['size']=[32,32]
        for name in ('stop_battle','confirm_stop_battle','select_dungeon','open_cairos','choose_giant',
                     'choose_dragon','choose_death','choose_hard','set_repeat_30'):
            rec.profile['actions'][name]=[4,5]
        rec.navigation=SimpleNamespace(specs={'registered':True})
        completed=[]
        self.w.start_remote('change','dungeon:dragon',lambda *a:completed.append(a))
        stages=[('running',{},'stop_battle'),('dungeon_stop_confirm',{'after_battle':True},'confirm_stop_battle'),
                ('finished',{},'open_sell'),('sell_select',{'targets':'0'},'cancel_sell'),
                ('finished',{},'select_dungeon'),('dungeon_world',{},'open_cairos'),
                ('dungeon_list',{'dungeon':'giant','hard_visible':True,'hard_unlocked':True},'choose_dragon'),
                ('dungeon_list',{'dungeon':'dragon','hard_visible':True,'hard_unlocked':True},'choose_hard'),
                ('dungeon_restart',{'dungeon':'dragon','difficulty':'hard','repeat':'10'},'set_repeat_30'),
                ('dungeon_restart',{'dungeon':'dragon','difficulty':'hard','repeat':'30'},'start')]
        for n,(state,facts,action) in enumerate(stages):
            rec.observation=Observation(state,facts,{})
            self.w.tick(n*2);self.w.tick(n*2+.1)
            self.assertEqual(self.w.last_action,action,state)
        rec.observation=Observation('running',{},{});self.w.tick(21);self.w.tick(21.1)
        self.assertEqual(completed[0][1],'succeeded')
        self.assertEqual(self.w.store.flag(self.w.id,'dungeon'),'dragon')
        self.assertFalse(self.w.store.unresolved(self.w.id))

    def test_kakao_queue_deduplicates_and_does_not_click_during_admission(self):
        f=remote_fixture.RemoteTests();f.setUp();self.addCleanup(f.doCleanups)
        c=f.commands;w=f.w
        for name in ('stop_battle','confirm_stop_battle','select_dungeon','open_cairos','choose_giant',
                     'choose_dragon','choose_death','choose_hard','set_repeat_30'):
            w.rec.profile['actions'][name]=[4,5]
        w.rec.navigation=SimpleNamespace(specs={'registered':True})
        self.assertIn('심연 Hard 30회',str(c.handle('owner','1번 용던 변경')))
        self.assertIn('중복 실행하지 않습니다',str(c.handle('owner','1번 용던 변경')))
        c.handle('owner','1번 죽던 변경')
        self.assertEqual(c.db.execute("SELECT status FROM commands WHERE action='dungeon:dragon'").fetchone()[0],'cancelled')
        with self.assertRaises(ValueError):c.handle('owner','3번 거던 변경')
        self.assertEqual(f.f.adb.taps,[])
        with patch.object(c.stop,'wait',side_effect=[False,True]):c.run()
        self.assertEqual(w.remote_ticket['action'],'dungeon:death')
        self.assertTrue(w.remote_ticket['channel_repeat'])
        self.assertEqual(f.f.adb.taps,[])
    def test_kakao_dragon_can_start_at_zero_crystals_after_blessing_run(self):
        from swmanager.world_arena_live import day
        import time

        w = self.w
        w.remote_ticket = None
        w.reason = 'ameria_complete'
        w.paused.set()
        w.crystal_blocked = True
        w.account['ameria_run_day'] = day()
        w.ameria_snapshot = {'count': 0, 'updated': time.time()}
        w.rec.profile['size'] = [32,32]
        for name in ('stop_battle','confirm_stop_battle','select_dungeon','open_cairos','choose_giant',
                     'choose_dragon','choose_death','choose_hard','set_repeat_30'):
            w.rec.profile['actions'][name] = [4,5]
        w.rec.navigation = SimpleNamespace(specs={'registered':True})
        proof = {'dungeon':'dragon','difficulty':'hard','repeat':'30','balance':0,'energy':10}
        w.rec.observation = Observation('dungeon_restart', proof, {})
        completed = []
        w.start_remote('explicit','dungeon:dragon',lambda *a: completed.append(a),channel_repeat=True)
        self.f.screen('dungeon_restart', proof, 2)
        self.assertEqual(w.last_action, 'start')
        self.f.screen('running', {**proof, 'ameria_remaining':0}, 4)
        self.assertEqual(completed[0][1], 'succeeded')
        self.assertFalse(w.activity.active)
        self.assertFalse(w.paused.is_set())
        self.assertFalse(w.store.unresolved(w.id))

    def test_automatic_charge_does_not_complete_dungeon_request(self):
        w=self.w;w.account['recharge']['enabled']=True
        w.remote_ticket['expires']=99999999999
        w.remote_ticket['phase']='selected'
        w.operation=w.store.begin(w.id,'purchase',w.period(),90,99,9999)
        w.expected={'purchase_done'}
        w.deadline=100
        w.baseline={'energy':50,'balance':1000}
        self.f.screen('purchase_done',{'balance':'910','energy':'350','completed':'true'},2)
        self.assertIsNotNone(w.remote_ticket)
        self.assertEqual(w.remote_ticket['action'],'dungeon:dragon')
        self.assertEqual(w.last_action,'close_purchase')
