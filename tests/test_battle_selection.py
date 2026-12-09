import json
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
from PIL import Image

from swmanager.channel_menu import account_branch,actions
from swmanager.dashboard import Dashboard
from swmanager.skill_catalog import SkillPlanner
from swmanager.vision import Recognizer
from swmanager.world_arena import Action,Controller
from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.world_arena_live import WorldCycle,WorldVision,day
from swmanager.world_arena_runtime import GuardedDispatcher,LocalRunner


ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'qa-native/battle-selection-20261101'


class BattleMenuTests(unittest.TestCase):
    def test_config_connects_both_accounts_to_normal_and_world_arena(self):
        cfg=json.loads((ROOT/'config.json').read_text(encoding='utf8'))
        for identity in ('account1','account2'):
            account=next(a for a in cfg['accounts'] if a['id']==identity)
            self.assertEqual(account.get('activity_mode','normal'),'normal')
            self.assertIn(identity,cfg['world_arena_validation_accounts'])
            profile=json.loads((ROOT/account['world_arena_profile']).read_text(encoding='utf8'))
            self.assertEqual(profile['account'],identity)
            self.assertGreaterEqual(len(profile['favorites']),10)

    def test_channel_battle_menu_contains_normal_and_world_arena_for_every_account(self):
        for number in ('1','2','3'):
            messages=[a['messageText'] for a in actions(account_branch(number,'전투'))]
            for text in ('던전 변경','차원 메뉴','시험의탑 메뉴','날개소모','월드아레나 현황'):
                self.assertIn(number+'번 '+text,messages)

    def test_desktop_battle_menu_contains_all_five_choices_without_starting(self):
        root=tk.Tk();root.withdraw()
        self.addCleanup(root.destroy)
        dashboard=object.__new__(Dashboard);dashboard.root=root
        dashboard.main=root;dashboard.inline_panel=None;dashboard.pages={};dashboard.nav={};dashboard.async_call=Mock()
        for number in ('1','2'):
            worker=SimpleNamespace(name=number+'번 계정',account={'activity_mode':'normal'})
            dashboard.activity_dialog(worker)
            window=dashboard.inline_panel
            body=window.winfo_children()[-1]
            labels=[w.cget('text') for w in body.winfo_children() if isinstance(w,tk.Button)]
            for text in ('던전 · 레이드','시험의탑','차원던전','아레나','월드아레나'):
                self.assertTrue(any(label.startswith(text+'   →') for label in labels),labels)
            window.destroy();dashboard.inline_panel=None
        dashboard.async_call.assert_not_called()


class WorldMenuAndNoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec=Recognizer(ROOT/'profiles/account2.json')
        cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')

    def adapter(self):
        profile=json.loads((ROOT/'profiles/world-arena-account2.json').read_text(encoding='utf8'))
        c=Controller('account2',profile['favorites'],planner=self.planner)
        vision=WorldVision(ROOT/'profiles',self.rec.energy_bank)
        return WorldScreenAdapter('account2',c,vision,profile,ROOT),c

    def test_account2_roster_is_observed_in_its_own_selected_favorites(self):
        adapter,c=self.adapter()
        image=Image.open(QA/'account2-favorites-normalized.png').convert('RGB')
        rows=json.loads((QA/'account2-roster-selected.json').read_text(encoding='utf8'))
        self.assertEqual(c.favorites,[row['id'] for row in rows])
        for row in rows:
            crop=np.asarray(image.crop(row['box']))
            self.assertEqual(adapter.identity(crop)[0],row['id'])
            self.assertIn(row['id'],self.planner.catalog['monsters'])
        self.assertEqual(adapter.account,'account2')

    def test_specific_spectator_notice_identifies_only_no_at_multiple_sizes(self):
        adapter,c=self.adapter()
        image=Image.open(QA/'spectator-notice.png').convert('RGB')
        for size in ((1000,562),(1240,698),(800,450)):
            frame=adapter.describe(image.resize(size,Image.Resampling.LANCZOS),time.monotonic())
            self.assertEqual((frame['stage'],frame['verified']),('spectator_notice',True))
            self.assertEqual(set(frame['controls']),{'decline_spectator'})
            action=c.plan(frame,time.monotonic())
            self.assertEqual((action.kind,action.value),('decline_spectator',False))
            c.data['pending_action']=None

    def test_no_button_alone_does_not_identify_the_modal(self):
        adapter,c=self.adapter()
        image=Image.new('RGB',(1000,562))
        source=Image.open(QA/'spectator-notice.png')
        image.paste(source.crop((526,350,656,399)),(526,350))
        frame=adapter.describe(image,time.monotonic())
        self.assertFalse(frame['verified'])
        self.assertNotIn('decline_spectator',frame['controls'])

    def test_runtime_declines_notice_then_continues_same_queue_without_extra_wing_reservation(self):
        c=Controller('account2',list('abcdefghij'));sent=[];saved=[]
        r=LocalRunner(c,lambda a,f:sent.append(a) is None,Mock(),lambda data:saved.append(data) is None)
        lobby={'account':'account2','verified':True,'match_id':'m','stage':'lobby','stage_id':'lobby',
               'mode':'ranking','wings':30,'captured_at':1.}
        self.assertEqual(r.step(lobby,1.).kind,'queue')
        notice={**lobby,'stage':'spectator_notice','stage_id':'spectator_notice','captured_at':1.1}
        self.assertEqual(r.step(notice,1.1).kind,'decline_spectator')
        self.assertIsNone(r.step({**notice,'captured_at':1.15},1.15))
        self.assertEqual(r.step({**lobby,'captured_at':1.2},1.2).kind,'queue')
        self.assertEqual(c.budget.data['pending'],{'id':'m','before':30})
        self.assertEqual(c.budget.data['completed'],0)
        self.assertIsNone(r.step({**lobby,'captured_at':1.3},1.3))
        self.assertEqual([a.kind for a in sent],['queue','decline_spectator','queue'])
        self.assertEqual(len(saved),3)

    def test_restarted_queue_at_the_named_notice_can_only_decline(self):
        c=Controller('account2',list('abcdefghij'));c.budget.reserve('m',30)
        c.data['pending_action']={'kind':'queue','value':None,'token':'m:queue'}
        sent=[];r=LocalRunner(c,lambda a,f:sent.append(a) is None,Mock(),lambda data:True)
        frame={'account':'account2','verified':True,'match_id':'m','stage':'spectator_notice',
               'stage_id':'spectator_notice','captured_at':1.}
        self.assertEqual(r.step(frame,1.).kind,'decline_spectator')
        self.assertEqual(len(sent),1)
        self.assertEqual(c.budget.data['pending']['id'],'m')

    def test_guard_never_uses_no_control_from_a_different_popup(self):
        taps=[];now=1.
        frame={'account':'account2','verified':True,'match_id':'m','stage':'result','stage_id':'result',
               'captured_at':now,'size':[1000,562],'controls':{'decline_spectator':[591,374]}}
        dispatch=GuardedDispatcher(lambda:frame,lambda p:taps.append(p) is None,lambda:now,lambda:False)
        self.assertFalse(dispatch(Action('decline_spectator',False,'no'),frame))
        self.assertFalse(taps)

    def test_normal_activity_cannot_leave_an_unsettled_world_match(self):
        cycle=object.__new__(WorldCycle);cycle.adapter=object()
        c=Controller('account2',list('abcdefghij'));c.budget.reserve('m',30)
        cycle.runtime=SimpleNamespace(controller=c,dispatch=Mock())
        cycle.facts=Mock()
        self.assertFalse(cycle.leave_for_activity(None,1.))
        cycle.facts.assert_not_called();cycle.runtime.dispatch.assert_not_called()

    def test_explicit_restart_continues_only_a_verified_spectator_notice(self):
        cycle=object.__new__(WorldCycle)
        c=Controller('account2',list('abcdefghij'));c.budget.reserve('m',30)
        c.data['pending_action']={'kind':'queue','value':None,'token':'m:queue'}
        cycle.runtime=LocalRunner(c,Mock(),Mock(),lambda data:True)
        cycle.adapter=SimpleNamespace(offline_verified=True)
        cycle.task={'day':day(),'live_verified':True}
        cycle.w=SimpleNamespace(id='account2',cfg={'world_arena_validation_accounts':['account2']})
        cycle.stopped=Mock(return_value=False);cycle.save=Mock()
        cycle.journal=SimpleNamespace(summary=Mock(return_value={'played':0}))
        cycle.fresh_facts=Mock(return_value={'verified':True,'stage':'spectator_notice','match_id':'m'})
        cycle.request_validation()
        self.assertTrue(cycle.task['enabled'])
        self.assertEqual(c.budget.data['pending'],{'id':'m','before':30})
        self.assertEqual(c.budget.data['limit'],1)
        self.assertEqual(c.data['pending_action']['kind'],'queue')

    def test_switching_to_normal_after_no_releases_only_the_interrupted_idle_queue(self):
        cycle=object.__new__(WorldCycle);now=time.monotonic()
        c=Controller('account2',list('abcdefghij'));c.budget.reserve('m',30)
        c.data['spectator_interrupted_queue']='m'
        c.data['pending_action']={'kind':'decline_spectator','value':False,'token':'m:spectator_notice:no'}
        dispatch=Mock(return_value=True)
        cycle.runtime=LocalRunner(c,dispatch,Mock(),lambda data:True)
        cycle.runtime.pending=(Action('decline_spectator',False,'m:spectator_notice:no'),now-.1,('m','spectator_notice','spectator_notice'))
        cycle.adapter=SimpleNamespace()
        cycle.task={'day':day(),'enabled':True,'live_verified':True,'runtime_revision':2,'no_more_matches':True}
        cycle.w=SimpleNamespace(id='account2',cfg={'mode':'live','world_arena_validation_accounts':['account2']},
                                operation=None,store=SimpleNamespace(unresolved=lambda a:[]))
        cycle.stopped=Mock(return_value=False);cycle.save=Mock();cycle.reload_validation_adapter=Mock()
        frame={'account':'account2','verified':True,'match_id':'m','stage':'lobby','stage_id':'lobby',
               'captured_at':now,'wings':30,'mode':'ranking'}
        cycle.facts=Mock(return_value=frame);cycle.last_evidence_stage=('m','lobby','lobby')
        self.assertTrue(cycle.tick(None,now))
        self.assertIsNone(c.budget.data['pending'])
        self.assertEqual(c.budget.data['completed'],0)
        self.assertFalse(cycle.task['enabled'])
        dispatch.assert_not_called()

    def test_stopped_old_queue_requires_three_seconds_of_verified_idle_lobby(self):
        cycle=object.__new__(WorldCycle)
        c=Controller('account1',list('abcdefghij'));c.budget.reserve('m',30)
        c.data['pending_action']={'kind':'queue','value':None,'token':'m:queue'}
        cycle.runtime=LocalRunner(c,Mock(),Mock(),lambda data:True)
        cycle.task={'no_more_matches':True,'enabled':True};cycle.save=Mock()
        frame={'verified':True,'stage':'lobby','match_id':'m','wings':30}
        self.assertTrue(cycle.hold_stopped_queue(frame,10.))
        self.assertTrue(cycle.hold_stopped_queue(frame,12.9))
        self.assertIsNotNone(c.budget.data['pending'])
        self.assertFalse(cycle.hold_stopped_queue({**frame,'verified':False},13.))
        self.assertTrue(cycle.hold_stopped_queue(frame,14.))
        self.assertTrue(cycle.hold_stopped_queue(frame,17.))
        self.assertIsNone(c.budget.data['pending'])
        self.assertIsNone(c.data['pending_action'])
        self.assertEqual(c.budget.data['completed'],0)
        self.assertFalse(cycle.task['enabled'])
        cycle.runtime.dispatch.assert_not_called()


if __name__=='__main__':unittest.main()
