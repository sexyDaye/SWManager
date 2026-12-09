"""User-reported idle buttons: real saved home/normal lobby, mocked device input."""
import json,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image
from rta_local.entry import LobbyEntry
from swmanager.vision import Recognizer
from swmanager.world_arena_live import WorldCycle
from swmanager.dashboard import Dashboard
from swmanager.reports import readable_summary

ROOT=Path(__file__).resolve().parents[1]

class EntryStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec=Recognizer(ROOT/'profiles/account2.json')
        cls.images={a:Image.open(ROOT/f'evidence/start-repair-20261103/{a}.png').convert('RGB') for a in ['account1','account2']}
        cls.choice=Image.open(ROOT/'profiles/templates/arena/choice_live_20261017.png').convert('RGB')

    def worker(self,account='account1'):
        w=SimpleNamespace(id=account,cfg={'_config_path':str(ROOT/'rta-config.json'),'input_backend':'mumu_direct'},
                          rec=self.rec,operation=None,history=[],device=Mock(),pause=Mock())
        w.store=Mock();w.store.unresolved.return_value=[]
        image=self.images[account];w.device.capture.return_value=image
        c=SimpleNamespace(w=w,task={'start_requested':{'batch':30,'at':time.time()}},stopped=Mock(return_value=False),save=Mock())
        return w,c,LobbyEntry(w),image

    def test_saved_current_account1_home_and_account2_normal_lobby_have_distinct_correct_routes(self):
        w,c,entry,image=self.worker('account1')
        self.assertEqual(entry.describe(image)['action'],'rta_open_world')
        w,c,entry,image=self.worker('account2')
        self.assertEqual(entry.describe(image)['action'],'rta_open_tab')
        self.assertEqual(entry.describe(self.choice)['xy'],[660,260])
        for width in [1000,1280,1920]:
            scaled=image.resize((width,round(width*.562)),Image.Resampling.LANCZOS)
            self.assertEqual(entry.describe(scaled)['action'],'rta_open_tab')

    def test_same_screen_and_black_interruption_do_not_replay_navigation(self):
        w,c,entry,image=self.worker('account2');entry.tick(c,image)
        for frame in [image,Image.new('RGB',image.size),image]:entry.tick(c,frame)
        self.assertEqual(w.device.tap.call_count,1)
        self.assertEqual(w.device.tap.call_args.args[0],(624,79))
        c.task['entry_pending']['sent_at']-=13;entry.tick(c,image)
        w.pause.assert_called_once_with('world_arena_entry_unacknowledged')
        self.assertNotIn('start_requested',c.task)

    def test_known_transition_acknowledges_and_chooses_world_card_not_normal_arena(self):
        w,c,entry,image=self.worker();entry.tick(c,image)
        w.device.capture.return_value=self.choice;entry.tick(c,self.choice)
        self.assertEqual(w.device.tap.call_count,2)
        self.assertEqual(c.task['entry_pending']['action'],'rta_choose_world')

    def test_actual_home_to_world_map_ack_uses_complete_arena_rules(self):
        w,c,entry,image=self.worker();entry.tick(c,image)
        world=Image.open(ROOT/'evidence/start-repair-20261103/account1-after-world.png').convert('RGB')
        self.assertEqual(entry.describe(world)['action'],'rta_open_building')
        w.device.capture.return_value=world;entry.tick(c,world)
        self.assertEqual(w.device.tap.call_count,2)
        self.assertEqual(c.task['entry_pending']['action'],'rta_open_building')

    def test_changed_promotion_art_uses_x_and_does_not_acknowledge_navigation(self):
        w, c, entry, home = self.worker()
        entry.tick(c, home)
        pending = dict(c.task['entry_pending'])
        promo = Image.open(ROOT/'profiles/templates/dungeon/promotion_generic_live_20261016.png').convert('RGB')
        promo = promo.resize((1000, 562), Image.Resampling.LANCZOS)
        promo.paste((50, 70, 95), (0, 93, 1000, 562))
        w.device.capture.return_value = promo
        entry.tick(c, promo)
        self.assertEqual(c.task['entry_pending'], pending)
        self.assertEqual(w.device.tap.call_args.args[0], (974, 67))
        self.assertEqual(c.task['entry_promotion_pending']['action'], 'rta_close_promotion')
        entry.tick(c, promo)
        entry.tick(c, Image.new('RGB', promo.size))
        w.device.capture.return_value = home
        entry.tick(c, home)
        self.assertNotIn('entry_promotion_pending', c.task)
        self.assertEqual(c.task['entry_pending']['action'], 'rta_open_world')
        self.assertEqual(w.device.tap.call_count, 2)

    def test_close_requires_the_same_verified_x_in_fresh_frame(self):
        w, c, entry, _ = self.worker('account2')
        promo = Image.open(ROOT/'profiles/templates/dungeon/promotion_generic_live_20261016.png').convert('RGB')
        promo = promo.resize((1000, 562), Image.Resampling.LANCZOS)
        changed = promo.copy()
        changed.paste((25, 35, 55), (950, 47, 997, 90))
        w.device.capture.return_value = changed
        entry.tick(c, promo)
        w.device.tap.assert_not_called()

    def test_selected_village_is_deselected_before_opening_map(self):
        w, c, entry, home = self.worker()
        selected = Image.open(ROOT/'profiles/templates/arena/home_wings_refresh.png').convert('RGB')
        w.device.capture.return_value = selected
        entry.tick(c, selected)
        self.assertEqual(c.task['entry_pending']['action'], 'rta_deselect_village')
        entry.tick(c, selected)
        self.assertEqual(w.device.tap.call_count, 1)
        w.device.capture.return_value = home
        entry.tick(c, home)
        self.assertEqual(c.task['entry_pending']['action'], 'rta_open_world')
        self.assertEqual(w.device.tap.call_count, 2)

    def test_start_request_services_real_completed_dungeon_before_world_map(self):
        w, c, entry, _ = self.worker('account2')
        complete = Image.open(ROOT/'qa-native/complete-recovery/account2-before.png').convert('RGB')
        c.can_service_dungeon = Mock(return_value=True)
        c.start_dungeon_service = Mock()
        c.tap = Mock()
        w.device.capture.return_value = complete
        self.assertEqual(entry.describe(complete, service=True)['action'], 'rta_open_completed_dungeon')
        entry.tick(c, complete)
        c.start_dungeon_service.assert_called_once_with('opening')
        c.tap.assert_called_once()
        self.assertIn('start_requested', c.task)
        self.assertNotIn('entry_pending', c.task)

    def test_lobby_completion_click_requires_fresh_badge_and_idle_lobby(self):
        from unittest.mock import Mock
        w, _, _, lobby = self.worker('account2')
        cycle = WorldCycle.__new__(WorldCycle)
        cycle.w = w
        cycle.can_service_dungeon = Mock(return_value=True)
        cycle.start_dungeon_service = Mock()
        cycle.tap = Mock()
        facts = {'verified':True,'stage':'lobby','wings':3,'match_id':'m'}
        cycle.facts = Mock(return_value=facts)
        lobby = lobby.resize((1000,562),Image.Resampling.LANCZOS)
        decorated = lobby.copy()
        badge = Image.open(ROOT/'profiles/templates/tower/repeat_complete.png').convert('RGB')
        decorated.paste(badge,(24,84))
        w.device.capture.return_value = lobby
        self.assertTrue(cycle.open_lobby_dungeon(decorated, facts))
        cycle.tap.assert_not_called()
        w.device.capture.return_value = decorated
        self.assertFalse(cycle.open_lobby_dungeon(decorated, {**facts,'stage':'matching'}))
        self.assertTrue(cycle.open_lobby_dungeon(decorated, facts))
        cycle.start_dungeon_service.assert_called_once_with('opening',origin='world_lobby')
        cycle.tap.assert_called_once()

    def test_return_to_lobby_keeps_existing_batch_and_never_readmits(self):
        w, c, _, lobby = self.worker('account2')
        cycle = WorldCycle.__new__(WorldCycle)
        cycle.w = w
        batch = {'id':'existing','after_rowid':18,'limit':30}
        cycle.task = {'batch_request':batch, 'start_requested':{'batch':30,'return_from_dungeon':True}}
        cycle.runtime = SimpleNamespace(controller=SimpleNamespace(budget=SimpleNamespace(data={})))
        cycle.facts = Mock(return_value={'account':w.id,'stage':'lobby','verified':True,'wings':3})
        cycle.record_wings = Mock()
        cycle.reconcile_idle_result = Mock(return_value=False)
        cycle.stopped = c.stopped
        cycle.save = c.save
        cycle.begin_batch = Mock()
        self.assertTrue(cycle.process_start(lobby,time.monotonic()))
        self.assertIs(cycle.task['batch_request'], batch)
        self.assertNotIn('start_requested', cycle.task)
        cycle.begin_batch.assert_not_called()

    def test_fresh_frame_change_stop_and_unresolved_transaction_block_input(self):
        for guard in ['fresh','stop','transaction']:
            w,c,entry,image=self.worker()
            if guard=='fresh':w.device.capture.return_value=Image.new('RGB',image.size)
            elif guard=='stop':c.stopped.return_value=True
            else:w.store.unresolved.return_value=[('uncertain',)]
            entry.tick(c,image);w.device.tap.assert_not_called()

    def test_unknown_or_missing_world_tab_is_not_a_navigation_target(self):
        w,c,entry,image=self.worker('account2')
        altered=image.copy();altered.paste((0,0,0),(490,0,800,105))
        self.assertIsNone(entry.describe(altered))
        c.task['start_requested']['at']-=91
        entry.tick(c,Image.new('RGB',image.size))
        w.pause.assert_called_once_with('world_arena_entry_screen_required');w.device.tap.assert_not_called()

    def test_both_accounts_own_their_pending_navigation_and_worker_processes_saved_intent(self):
        instances=[self.worker(a) for a in ['account1','account2']]
        for w,c,entry,image in instances:
            cycle=WorldCycle.__new__(WorldCycle);cycle.w=w;cycle.task=c.task;cycle.save=c.save;cycle.stopped=c.stopped
            cycle.runtime=SimpleNamespace(controller=SimpleNamespace(budget=SimpleNamespace(data={})))
            cycle.facts=Mock(return_value={'account':w.id,'stage':'unknown','verified':False})
            self.assertTrue(cycle.process_start(image,time.monotonic()))
        self.assertEqual(instances[0][1].task['entry_pending']['action'],'rta_open_world')
        self.assertEqual(instances[1][1].task['entry_pending']['action'],'rta_open_tab')
        self.assertIsNot(instances[0][1].task['entry_pending'],instances[1][1].task['entry_pending'])

class ConsistentMenuTests(unittest.TestCase):
    def test_wings_require_current_matching_account_serial_and_capture_session(self):
        for source in [None,{'account':'account2','serial':'two','session':'new','remaining':28},
                       {'account':'account1','serial':'one','session':'old','remaining':28}]:
            s={'id':'account1','activity_mode':'world_arena_only','world_arena':{
                'remaining':28,'require_wing_provenance':True,'device_serial':'one','wing_session':'new',
                'wing_observation':source}}
            self.assertIn('미확인',readable_summary(s)['resources'])
        s['world_arena']['wing_observation']={'account':'account1','serial':'one','session':'new','remaining':28}
        self.assertIn('28 / 30',readable_summary(s)['resources'])

    def test_wing_record_never_accepts_other_account_or_normal_arena_wings(self):
        c=WorldCycle.__new__(WorldCycle);c.w=SimpleNamespace(id='account1',account={'serial':'one'});c.task={'wing_session':'new'}
        for frame in [{'account':'account2','verified':True,'stage':'lobby','wings':27},
                      {'account':'account1','verified':True,'stage':'normal_arena_lobby','wings':12}]:
            self.assertFalse(c.record_wings(frame));self.assertNotIn('remaining',c.task)
        self.assertTrue(c.record_wings({'account':'account1','verified':True,'stage':'lobby','wings':28}))
        self.assertEqual(c.task['wing_observation']['serial'],'one')

    def test_exclusive_mode_uses_same_world_arena_dialog_as_normal_mode(self):
        d=Dashboard.__new__(Dashboard);d.world_arena_dialog=Mock()
        w=SimpleNamespace(account={'activity_mode':'world_arena_only'})
        d.activity_dialog(w);d.world_arena_dialog.assert_called_once_with(w)

    def test_both_world_dialogs_have_one_total30_button_and_no_legacy_validation_or_daily_route(self):
        labels=[]
        d=Dashboard.__new__(Dashboard);d.root=Mock();d.label=Mock();d.open_panel=Mock();d.close_panel=Mock()
        d.start_world_arena_batch=Mock();d.button=lambda parent,text,*args,**kw: labels.append(text) or Mock()
        for mode in ['normal','world_arena_only']:
            labels.clear();worker=SimpleNamespace(name='계정',id='account1',account={'activity_mode':mode},world_cycle=SimpleNamespace(task={'automation_blocked':True}))
            d.world_arena_dialog(worker)
            self.assertEqual(len([s for s in labels if '날개 소진' in s]),1)
            self.assertFalse(any('검증' in s or '1경기' in s or '남은 날개' in s for s in labels))

    def test_pending_batch_overrides_old_block_banner_for_both_accounts(self):
        for account,mode in [('account1','world_arena_only'),('account2','normal')]:
            s={'id':account,'activity_mode':mode,'state':'world_arena_starting','world_arena':{
                'automation_blocked':True,'start_requested':{'batch':30},'start_wait_reason':'월드아레나 탭으로 이동 중입니다.'}}
            report=readable_summary(s)
            self.assertEqual(report['badge'],'시작 대기');self.assertNotIn('검증',report['headline'])
            self.assertIn('탭으로',report['detail']);self.assertIn('오늘 0/30',report['progress'])

if __name__=='__main__':unittest.main()
