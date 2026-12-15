"""2026-12-14 game update: new World Boss lobby ('전투하기 / 남은 횟수 N/3'), [1회 전투]/[3회 전투] selector,
3-deck preparation, combined reward screen. Three profiles; crystals are never used."""
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock,patch

import test_safety as safety
from PIL import Image
from swmanager import world_boss as wb
from swmanager.vision import Observation,Recognizer
from swmanager.world_boss import day,phrase_points,remaining_of

ROOT=Path(__file__).resolve().parents[1]
FIX=ROOT/'tests/fixtures/world-boss-20261214'
REAL_TIME=time.time


def line(*words):
    """OCR line from (text,x,y) words."""
    ws=[{'text':t,'xy':[x,y]} for t,x,y in words]
    return {'text':''.join(w['text'] for w in ws),'words':ws}


def lobby(remaining,label=None,open_list=False):
    lines=[line(('전투하기',767,392)),line(('남은',745,415),('횟수',770,415),('%d/3'%remaining,805,415))]
    if label:lines.append(line(('%d회'%label,752,352),('전투',782,352)))
    if open_list:
        lines.append(line(('1회',752,300),('전투',782,300)))
        lines.append(line(('3회',752,326),('전투',782,326)))
    return lines


TRIPLE_PREP=[line(('자동배치',872,92)),line(('덱',300,150),('1',320,150)),line(('20/20',300,180)),
             line(('20/20',500,180)),line(('20/20',700,180)),line(('전투취소',760,505)),
             line(('10x3',850,505),('3회',890,505),('전투',920,505))]
EMPTY_TRIPLE_PREP=[line(('자동배치',872,92)),line(('0/20',300,180)),line(('0/20',500,180)),line(('0/20',700,180)),
                   line(('전투취소',760,505)),line(('10x3',850,505),('3회',890,505),('전투',920,505))]
REWARD=[line(('월드보스',480,40),('보상',540,40)),line(('선택',300,500),('강화',330,500)),
        line(('선택',420,500),('판매',450,500)),line(('확인',600,500))]


class Recognition(unittest.TestCase):
    def test_new_lobby_is_the_lobby_on_three_profiles(self):
        image=Image.open(FIX/'account1-lobby-0of3.png').convert('RGB')
        for account in ('account1','account2','account3'):
            rec=Recognizer(ROOT/'profiles'/(account+'.json'));rec.world_boss.enabled=True
            o=rec.recognize(image)
            self.assertEqual(o.state,'wb_lobby',account)
            self.assertEqual(o.facts.get('lobby'),'v2');self.assertEqual(o.facts['start_xy'],[767,404])
            self.assertEqual(o.facts['close_xy'],[882,46])

    def test_new_single_preparation_on_three_profiles(self):
        # 2026-12-15 08:35 옥절: the 1회 preparation got a new header ('(?)' mark) and '⚡10 전투시작'; unknown -> paused 08:38.
        image=Image.open(FIX/'account2-prep-1run-20261215.png').convert('RGB')
        for account in ('account1','account2','account3'):
            rec=Recognizer(ROOT/'profiles'/(account+'.json'));rec.world_boss.enabled=True
            o=rec.recognize(image)
            self.assertEqual(o.state,'wb_preparation',account)
            self.assertEqual((o.facts['auto_xy'],o.facts['start_xy'],o.facts['close_xy']),([872,92],[891,391],[891,495]))
            self.assertEqual(o.facts.get('selected_count'),0);self.assertIs(o.facts['selected_verified'],False)

    def test_triple_notice_and_triple_lobby_on_three_profiles(self):
        # 2026-12-16 08:26 다에·옥절: '월드보스 3회 전투를 이용할 수 있습니다.' over a dimmed lobby -> unknown, paused 08:29.
        new=ROOT/'tests/fixtures/world-boss-20261216'
        for account in ('account1','account2','account3'):
            rec=Recognizer(ROOT/'profiles'/(account+'.json'));rec.world_boss.enabled=True
            for name in ('account1-triple-notice.png','account2-triple-notice-rank-tip.png'):
                o=rec.recognize(Image.open(new/name).convert('RGB'))
                self.assertEqual((o.state,o.facts.get('close_xy')),('wb_triple_notice',[614,247]),(account,name))
            o=rec.recognize(Image.open(new/'account1-lobby-triple-3of3.png').convert('RGB'))
            self.assertEqual((o.state,o.facts.get('lobby')),('wb_lobby','v2'),account)

    def test_real_three_deck_preparation_on_three_profiles(self):
        # 2026-12-16 08:35 three accounts: the 3-deck screen was unknown and whole-screen OCR missed its words (08:38 pause).
        from types import SimpleNamespace
        from swmanager.world_boss import WorldBossCycle
        new=ROOT/'tests/fixtures/world-boss-20261216'
        for account in ('account1','account2','account3'):
            rec=Recognizer(ROOT/'profiles'/(account+'.json'));rec.world_boss.enabled=True
            for name,decks in (('account2-triple-prep-filled.png',[20,20,20]),('account1-triple-prep-empty.png',[0,0,0])):
                image=Image.open(new/name)
                o=rec.recognize(image.convert('RGB'))
                self.assertEqual((o.state,o.facts.get('decks')),('wb_preparation',3),(account,name))
                self.assertEqual((o.facts['auto_xy'],o.facts['start_xy'],o.facts['close_xy']),([905,91],[889,391],[890,497]))
                c=WorldBossCycle.__new__(WorldBossCycle);c.task={};c.w=SimpleNamespace(last_image=image,id=account)
                c.ocr_cache={'deck%d'%i:{'at':0,'text':'%d/20'%decks[i]} for i in range(3)}   # an earlier equal read
                self.assertEqual(c.deck_counts(),decks,(account,name))

    def test_real_three_run_result_on_three_profiles(self):
        new=ROOT/'tests/fixtures/world-boss-20261216'
        for account in ('account1','account2','account3'):
            rec=Recognizer(ROOT/'profiles'/(account+'.json'));rec.world_boss.enabled=True
            o=rec.recognize(Image.open(new/'account1-triple-result.png').convert('RGB'))
            self.assertEqual((o.state,o.facts.get('runs'),o.facts.get('next_xy')),('wb_result',3,[500,520]),account)

    def test_real_three_run_reward_is_closed_by_its_x_on_three_profiles(self):
        # 2026-12-16 08:53: '월드보스 보상' of three runs has only X / 선택 강화 / 선택 판매; never the sell/upgrade buttons.
        new=ROOT/'tests/fixtures/world-boss-20261216'
        for account in ('account1','account2','account3'):
            rec=Recognizer(ROOT/'profiles'/(account+'.json'));rec.world_boss.enabled=True
            o=rec.recognize(Image.open(new/'account1-triple-reward.png').convert('RGB'))
            self.assertEqual((o.state,o.facts.get('next_xy')),('wb_reward',[875,47]),account)

    def test_energy_on_the_real_lobby_three_profiles(self):
        from types import SimpleNamespace
        from swmanager.world_boss import WorldBossCycle
        image=Image.open(FIX/'account1-lobby-0of3.png')
        for account in ('account1','account2','account3'):
            c=WorldBossCycle.__new__(WorldBossCycle);c.task={}
            c.w=SimpleNamespace(last_image=image,id=account,rec=Recognizer(ROOT/'profiles'/(account+'.json')))
            self.assertEqual(c.energy_read(),323)

    def test_words(self):
        self.assertEqual(remaining_of('전투하기남은횟수0/3'),0)
        self.assertEqual(remaining_of('남은횟수O/3'),0)
        self.assertEqual(remaining_of('남은횟수3/3'),3)
        self.assertIsNone(remaining_of('도전가능횟수'))
        self.assertEqual(phrase_points(TRIPLE_PREP,'3회전투'),[[905,505]])
        self.assertEqual(phrase_points(lobby(3,3,True),'3회전투'),[[767,352],[767,326]])


class Flow(unittest.TestCase):
    def setUp(self):
        self.f=safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.c=self.w.world_boss;self.clock=100;self.offset=0
        self.w.rec.profile['size']=[32,32]
        self.w.arena_cycle.tap=Mock(return_value=True);self.w.streak=2
        self.screen={};self.energy=200
        self.c.ocr=self.fake_ocr
        clock=patch('time.time',lambda:REAL_TIME()+self.offset);clock.start();self.addCleanup(clock.stop)
        update=patch.object(wb,'UPDATE_DAY','2000-01-01');update.start();self.addCleanup(update.stop)
        self.c.callback=Mock();self.reset()

    def fake_ocr(self,box,scale=2):
        if box==wb.ENERGY_BOX:return [line(('%d/500'%self.energy,250,20))]
        if box in wb.DECK_BOXES:return [line(('%d/20'%self.screen.get('decks',0),55,160))]
        if box==wb.LOBBY_BOX:return self.screen.get('lobby',[])
        return self.screen.get('full',[])

    def reset(self,played=0):
        self.c.task={'enabled':True,'id':'boss-'+uuid.uuid4().hex,'day':day(),'phase':'entry','played':played,'started':time.time()}
        self.c.save();self.c.attempts={};self.c.last_input=-1e9;self.c.ocr_cache={}

    def unlock(self):self.w.store.flag(self.w.id,'world_boss_triple_unlocked',{'day':'2000-01-01','at':0})   # a past day (not today)

    def step(self,state,facts=None,lobby_lines=None,full=None,seconds=3):
        if lobby_lines is not None:self.screen['lobby']=lobby_lines
        if full is not None:self.screen['full']=full
        o=Observation(state,facts or {},{});self.w.rec.observation=o;self.w.rec.changed=None
        self.w.streak=2;self.clock+=seconds;self.offset+=seconds
        return self.c.tick(o,self.clock)

    def v2(self,remaining,label=None,open_list=False):
        return self.step('wb_lobby',{'start_xy':[767,404],'close_xy':[882,46],'lobby':'v2'},lobby(remaining,label,open_list))

    def names(self):return [call.args[1] for call in self.w.arena_cycle.tap.call_args_list]
    def point(self,name):return [call.args[2] for call in self.w.arena_cycle.tap.call_args_list if call.args[1]==name]

    def old_prepare_and_fight(self):
        self.step('wb_preparation',{'selected_count':0,'selected_verified':False,'auto_xy':[872,92],'start_xy':[891,391]})
        self.step('wb_preparation',{'selected_count':20,'selected_verified':True,'auto_xy':[872,92],'start_xy':[891,391]})
        self.step('wb_result',{'next_xy':[500,520]})
        self.step('wb_reward',{'next_xy':[500,514]})

    def test_first_day_on_new_client_three_single_runs_on_all_accounts(self):
        for account in ('account1','account2','account3'):
            self.w.id=account;self.reset();self.w.arena_cycle.tap.reset_mock()
            for remaining in (3,2,1):
                self.v2(remaining,1 if remaining==3 else None)
                self.v2(remaining,1 if remaining==3 else None)
                self.assertEqual(self.c.task.get('mode'),'single')
                self.old_prepare_and_fight()
                self.assertEqual(self.c.daily()['played'],4-remaining)
            self.v2(0);self.v2(0)
            self.assertEqual(self.c.task['phase'],'return')
            self.assertEqual(self.names().count('world_boss_start'),3)
            self.assertNotIn('world_boss_mode_menu',self.names())   # 3회 not tried before it unlocks
            self.assertTrue(self.w.store.flag(account,'world_boss_triple_unlocked'))

    def test_unlocked_three_runs_in_one_entry(self):
        for account in ('account1','account2','account3'):
            self.w.id=account;self.reset();self.unlock();self.w.arena_cycle.tap.reset_mock()
            self.v2(3,1);self.v2(3,1)
            self.assertEqual(self.point('world_boss_mode_menu'),[[767,352]])
            self.v2(3,1,open_list=True)
            self.assertEqual(self.point('world_boss_mode_pick'),[[767,326]])
            self.v2(3,3);self.v2(3,3)
            self.assertEqual(self.c.task['mode'],'triple');self.assertIn('world_boss_open_prepare',self.names())
            # 3-deck preparation (no template yet: read by words)
            self.step('unknown',{},full=EMPTY_TRIPLE_PREP)
            self.assertEqual(self.point('world_boss_auto_select'),[[872,92]])
            self.step('unknown',{},full=TRIPLE_PREP);self.step('unknown',{},full=TRIPLE_PREP)
            self.assertEqual(self.point('world_boss_start'),[[905,505]])
            self.assertEqual(self.c.task['played_before_start'],0)
            for _ in range(70):self.step('unknown',{},full=[line(('BOSS',500,100))])   # about 3.5 minutes of scenes
            self.assertFalse(self.w.paused.is_set())
            self.step('unknown',{},full=REWARD)
            self.assertEqual(self.c.daily()['played'],3)
            self.assertEqual(self.point('world_boss_claim_reward'),[[600,500]])
            self.v2(0);self.v2(0)
            self.assertEqual(self.c.task['phase'],'return')
            self.assertEqual(self.names().count('world_boss_start'),1)
            self.assertNotIn('world_boss_open_shop',self.names())

    def test_triple_notice_is_closed_then_the_lobby_picks_three_runs(self):
        for account in ('account1','account2','account3'):
            self.w.id=account;self.reset();self.w.arena_cycle.tap.reset_mock()
            self.w.store.flag(account,'world_boss_triple_unlocked',None)
            self.step('wb_triple_notice',{'close_xy':[614,247]})
            self.assertEqual(self.point('world_boss_close_triple_notice'),[[614,247]])
            self.assertFalse(self.w.paused.is_set())
            self.v2(3,3);self.v2(3,3)      # only '3회 전투' shown: the game offers it
            self.assertEqual(self.c.task['mode'],'triple',account)
            self.assertIn('world_boss_open_prepare',self.names())

    def test_three_deck_template_screen_auto_places_and_starts_three_runs(self):
        prep={'auto_xy':[905,91],'start_xy':[889,391],'close_xy':[890,497],'decks':3,'selected_verified':False}
        for account in ('account1','account2','account3'):
            self.w.id=account;self.reset();self.unlock();self.w.arena_cycle.tap.reset_mock()
            self.v2(3,3);self.v2(3,3)
            self.assertEqual(self.c.task['mode'],'triple')
            self.screen['decks']=0
            self.step('wb_preparation',prep)
            self.assertEqual(self.point('world_boss_auto_select'),[[905,91]])
            self.step('wb_preparation',prep);self.step('wb_preparation',prep)
            self.assertNotIn('world_boss_start',self.names())          # still 0/20
            self.screen['decks']=20
            self.step('wb_preparation',prep);self.step('wb_preparation',prep)
            self.assertEqual(self.point('world_boss_start'),[[889,391]],account)
            self.assertEqual(self.c.runs(),3)
            self.assertFalse(self.w.paused.is_set())

    def test_restart_does_not_reuse_an_old_auto_select_time(self):
        prep={'auto_xy':[905,91],'start_xy':[889,391],'close_xy':[890,497],'decks':3,'selected_verified':False}
        self.unlock();self.v2(3,3);self.v2(3,3)
        self.c.task.update(auto_selected=True,auto_at=time.time()-800)   # tapped before a restart
        self.screen['decks']=20
        self.step('wb_preparation',prep)
        self.assertNotIn('world_boss_cancel_prepare',self.names())
        self.step('wb_preparation',prep)
        self.assertEqual(self.point('world_boss_start'),[[889,391]])
        self.step('wb_result',{'next_xy':[500,520],'runs':3})
        self.assertEqual(self.c.daily()['played'],3)

    def test_three_deck_screen_while_one_run_is_wanted_is_cancelled(self):
        prep={'auto_xy':[905,91],'start_xy':[889,391],'close_xy':[890,497],'decks':3,'selected_verified':False}
        self.energy=20;self.unlock()
        self.v2(3,1);self.v2(3,1)
        self.assertEqual(self.c.task['mode'],'single')
        self.step('wb_preparation',prep)
        self.assertEqual(self.point('world_boss_cancel_prepare'),[[890,497]])
        self.assertNotIn('world_boss_start',self.names())

    def test_three_run_result_on_old_screens_counts_three(self):
        self.reset();self.unlock()
        self.v2(3,3);self.v2(3,3)
        self.step('wb_preparation',{'selected_count':20,'selected_verified':True,'auto_xy':[872,92],'start_xy':[891,391],'close_xy':[891,495]},full=TRIPLE_PREP)
        self.step('wb_preparation',{'selected_count':20,'selected_verified':True,'auto_xy':[872,92],'start_xy':[891,391],'close_xy':[891,495]},full=TRIPLE_PREP)
        self.step('wb_preparation',{'selected_count':20,'selected_verified':True,'auto_xy':[872,92],'start_xy':[891,391],'close_xy':[891,495]},full=TRIPLE_PREP)
        self.assertEqual(self.point('world_boss_start'),[[905,505]])
        self.step('wb_result',{'next_xy':[500,520]})
        self.assertEqual(self.c.daily()['played'],3)

    def test_energy_under_thirty_keeps_single(self):
        self.unlock();self.energy=25
        self.v2(3,1);self.v2(3,1)
        self.assertNotIn('world_boss_mode_menu',self.names());self.assertEqual(self.c.task['mode'],'single')
        self.assertIn('world_boss_open_prepare',self.names())

    def test_triple_shortage_goes_back_to_single_without_crystals(self):
        self.unlock()
        self.v2(3,3);self.v2(3,3)
        self.step('unknown',{},full=EMPTY_TRIPLE_PREP)
        self.step('unknown',{},full=TRIPLE_PREP);self.step('unknown',{},full=TRIPLE_PREP)
        self.step('wb_shortage',{'shop_xy':[406,348],'close_xy':[742,157]})
        self.assertIn('world_boss_close_shortage',self.names());self.assertNotIn('world_boss_open_shop',self.names())
        self.step('unknown',{},full=TRIPLE_PREP)
        self.assertEqual(self.point('world_boss_cancel_prepare'),[[760,505]])
        self.v2(3,3)
        self.assertEqual(self.point('world_boss_mode_menu'),[[767,352]])
        self.v2(3,3,open_list=True)
        self.assertEqual(self.point('world_boss_mode_pick'),[[767,300]])
        self.v2(3,1);self.v2(3,1)
        self.assertEqual(self.c.task['mode'],'single');self.assertFalse(self.c.task.get('funds_wait'))
        self.assertEqual(self.names()[-1],'world_boss_open_prepare')

    def test_triple_not_selectable_falls_back_once_a_day(self):
        self.unlock()
        for _ in range(2):
            self.v2(3,1);self.v2(3,1);self.v2(3,1,open_list=True)
        self.v2(3,1);self.v2(3,1)
        self.assertEqual(self.names().count('world_boss_mode_menu'),2)
        self.assertEqual(self.c.task['mode'],'single')
        self.assertEqual(self.w.store.flag(self.w.id,'world_boss_triple_off')['day'],day())

    def test_unread_three_decks_cancel_to_single(self):
        self.unlock()
        self.v2(3,3);self.v2(3,3)
        self.step('unknown',{},full=EMPTY_TRIPLE_PREP)
        for _ in range(17):self.step('unknown',{},full=EMPTY_TRIPLE_PREP)
        self.assertTrue(self.c.task.get('force_single'));self.assertIn('world_boss_cancel_prepare',self.names())
        self.assertNotIn('world_boss_start',self.names())

    def test_remaining_needs_two_equal_reads_and_unknown_frames_pause_after_timeout(self):
        self.v2(3,1)
        self.assertNotIn('world_boss_open_prepare',self.names())
        self.reset()
        for _ in range(62):self.step('unknown',{},full=[line(('???',500,300))])
        self.assertTrue(self.w.paused.is_set())

    def test_single_preparation_without_template_read_by_words(self):
        self.v2(3,1);self.v2(3,1)
        prep=[line(('자동배치',872,92)),line(('0/20',890,300)),line(('전투취소',890,495)),line(('전투시작',891,391))]
        ready=[line(('자동배치',872,92)),line(('20/20',890,300)),line(('전투취소',890,495)),line(('전투시작',891,391))]
        self.step('unknown',{},full=prep)
        self.assertEqual(self.point('world_boss_auto_select'),[[872,92]])
        self.step('unknown',{},full=ready);self.step('unknown',{},full=ready)
        self.assertEqual(self.point('world_boss_start'),[[891,391]])
        self.step('unknown',{},full=REWARD)
        self.assertEqual(self.c.daily()['played'],1)


if __name__=='__main__':unittest.main()
