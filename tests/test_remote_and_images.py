import json,re,threading,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from swmanager.channel_menu import actions
import test_safety
from swmanager.remote import RemoteCommands,parse_command,SkillServer,skill_response
from swmanager.report_image import render_report
from swmanager.vision import Observation,Recognizer
from swmanager.engine import validate_config

class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.name='1번 계정';self.w.id='account1';self.w.account['id']='account1'
        self.w.rec.validate_live=lambda *args:None
        self.w.rec.profile['size']=[32,32];self.w.rec.profile['actions']['open_remote_charge']=[4,5]
        self.m=SimpleNamespace(workers=[self.w],emergency=self.f.emergency,store=self.f.store,notifier=self.f.notifier)
        self.commands=RemoteCommands(self.m,Path(self.f.temp.name)/'remote.db');self.addCleanup(self.commands.db.close)
    def test_strict_account_selection(self):
        self.assertEqual(parse_command('3번 계정 재시작'),('account3','restart'))
        self.assertEqual(parse_command('1번 에너지 충전'),('account1','purchase'))
        self.assertEqual(parse_command('2번 번개충전'),('account2','purchase'))
        self.assertEqual(parse_command('2번 던전 재시작'),('account2','restart'))
        for bad in ('모두 구매','4번 번개구매','1번 10회 구매','1번 번개구매 추가'):
            with self.assertRaises(ValueError):parse_command(bad)
        with self.assertRaises(ValueError):self.commands.handle('owner','3번 재시작')

    def test_help_never_creates_a_purchase(self):
        self.assertIn('계정을 선택',self.commands.handle('owner','도움말')['template']['outputs'][0]['textCard']['description'])
        self.assertEqual(self.commands.db.execute('select count(*) from commands').fetchone()[0],0)

    def test_button_menu_covers_all_accounts_and_does_not_queue_on_render(self):
        for text in ('현황', '접수했습니다', '해당 계정은 연결되어 있지 않습니다'):
            buttons=skill_response(text)['template']['quickReplies']
            self.assertEqual(len(buttons),2)
            self.assertEqual(buttons[0]['messageText'],'현황')
            self.assertEqual(buttons[-1]['messageText'],'메뉴')
            self.assertTrue(all(len(b['label'])<=14 and b['action']=='message' for b in buttons))
            self.assertFalse(any('충전' in b['messageText'] for b in buttons))
        self.assertNotIn('quickReplies',skill_response('인증 실패',False)['template'])
        self.commands.handle('owner','메뉴')
        self.assertEqual(self.commands.db.execute('select count(*) from commands').fetchone()[0],0)

    def test_account_menu_read_only_and_context_buttons(self):
        response=self.commands.handle('owner','1번 현황')
        text=response['template']['outputs'][0]['textCard']['description']
        self.assertIn('번개',text)
        self.assertIn('화면 확인',text)
        commands={x['messageText'] for x in actions(response)}
        self.assertIn('1번 관리 메뉴',commands)
        self.assertIn('1번 전투 메뉴',commands)
        self.assertEqual(self.commands.db.execute('select count(*) from commands').fetchone()[0],0)
        self.assertFalse(self.w.paused.is_set())

    def test_control_commands_queue_without_immediate_input(self):
        self.assertEqual(parse_command('2번 재개'),('account2','resume'))
        self.assertEqual(parse_command('3번 일시정지'),('account3','pause'))
        self.commands.handle('owner','1번 일시정지')
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.commands.db.execute('select action,status from commands').fetchone(),('pause','queued'))
        self.assertEqual(self.f.adb.taps,[])
    def test_rta_input_priority_keeps_other_account_command_queued(self):
        from swmanager.windows_input import WindowsInputError
        from unittest.mock import Mock
        self.commands.handle('owner','1번 던전 재시작')
        original=self.w.start_remote
        self.w.start_remote=Mock(side_effect=WindowsInputError('windows_realtime_yield'))
        with patch.object(self.commands.stop,'wait',side_effect=[False,True]):self.commands.run()
        self.assertEqual(self.commands.db.execute('SELECT status FROM commands').fetchone()[0],'queued')
        self.assertEqual(self.f.adb.taps,[])
        def finish(cid,action,callback):callback(cid,'succeeded','done')
        self.w.start_remote=Mock(side_effect=finish)
        with patch.object(self.commands.stop,'wait',side_effect=[False,True]):self.commands.run()
        self.assertEqual(self.commands.db.execute('SELECT status FROM commands').fetchone()[0],'succeeded')

    def test_queued_pause_and_resume_apply_without_game_clicks(self):
        self.commands.handle('owner','1번 일시정지')
        with patch.object(self.commands.stop,'wait',side_effect=[False,True]):self.commands.run()
        self.assertTrue(self.w.activity.active)
        self.assertEqual(self.w.activity.task['goal'],'pause')
        self.commands.handle('owner','1번 재개')
        with patch.object(self.commands.stop,'wait',side_effect=[False,True]):self.commands.run()
        self.assertFalse(self.w.paused.is_set())
        self.assertFalse(self.w.activity.active)
        self.assertEqual(self.f.adb.taps,[])

    def test_resume_pending_purchase_cannot_reset_ledger(self):
        self.f.store.begin('account1','purchase','session',90,1,90)
        self.commands.handle('owner','1번 재개')
        with patch.object(self.commands.stop,'wait',side_effect=[False,True]):self.commands.run()
        self.assertEqual(self.commands.db.execute('select status from commands').fetchone()[0],'failed')
        self.assertEqual(len(self.f.store.unresolved('account1')),1)
        self.assertEqual(self.f.adb.taps,[])

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_remote_purchase_can_continue_from_charge_dialog(self):
        self.f.rec.observation=Observation('charge_method',{}, {})
        self.w.start_remote('charge','purchase',lambda *x:None)
        self.f.screen('charge_method',now=0)
        self.assertEqual(self.w.last_action,'charge_shop')

    def test_remote_restart_sells_and_starts_finished_dungeon(self):
        results=[]
        self.f.rec.observation=Observation('finished',{}, {})
        self.w.start_remote('restart','restart',lambda *x:results.append(x))
        self.f.screen('finished',now=0)
        self.f.screen('sell_select',{'targets':1},1)
        self.f.screen('sell_confirm',{'sale_confirmed':True},2)
        self.f.screen('sold',now=3)
        self.f.screen('sell_select',{'targets':0},3.5)
        self.f.screen('sold',now=3.8)
        self.f.screen('restart',{'repeat':30},4)
        self.f.screen('running',now=5)
        self.assertEqual(results[0][1],'succeeded')
        self.assertEqual(self.w.restarts,1)
        self.assertEqual(self.f.store.unresolved('account1'),[])
        self.assertIsNone(self.w.remote_ticket)

    def test_remote_restart_preserves_running_battle(self):
        results=[]
        self.w.start_remote('restart','restart',lambda *x:results.append(x))
        self.assertEqual(results[0][1],'succeeded')
        self.assertEqual(self.f.adb.taps,[])
    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_single_message_queues_once_without_confirmation(self):
        text=self.commands.handle('owner','1번 에너지충전')
        self.assertIn('요청 접수',str(text))
        self.assertNotIn('실행확인',text)
        self.commands.handle('owner','1번 번개구매')
        self.assertEqual(self.commands.db.execute("select count(*) from commands where status='queued'").fetchone()[0],1)
        self.assertEqual(self.f.adb.taps,[])

    def test_old_confirmation_cannot_queue_any_command(self):
        text=self.commands.handle('owner','실행확인 abcdef123456')
        self.assertIn('필요 없습니다',text)
        self.assertEqual(self.commands.db.execute('select count(*) from commands').fetchone()[0],0)

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_successful_retry_within_ten_seconds_is_coalesced(self):
        self.commands.handle('owner','1번 에너지충전')
        self.commands.db.execute("update commands set status='succeeded'")
        self.commands.handle('owner','1번 에너지충전')
        self.assertEqual(self.commands.db.execute('select count(*) from commands').fetchone()[0],1)
        self.commands.db.execute('update commands set expires=?',(time.time()+280,))
        self.commands.handle('owner','1번 에너지충전')
        self.assertEqual(self.commands.db.execute("select count(*) from commands where status='queued'").fetchone()[0],1)

    def test_new_dispatcher_cancels_legacy_unconfirmed_requests(self):
        self.commands.db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)',('old','owner','account1','purchase',time.time()+300,'confirm',''))
        other=RemoteCommands(self.m,Path(self.f.temp.name)/'remote.db');self.addCleanup(other.db.close)
        self.assertEqual(other.db.execute("select status from commands where id='old'").fetchone()[0],'cancelled')

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_one_remote_purchase_when_auto_recharge_disabled(self):
        self.w.account['recharge'].update(enabled=False,max_count=None,max_crystals=None)
        results=[];self.w.start_remote('test','purchase',lambda *x:results.append(x))
        self.f.screen('running',now=0)
        self.assertEqual(self.w.last_action,'open_remote_charge')
        facts={'product':'III','gain':300,'price':90,'balance':1000,'energy':700}
        self.f.screen('shop',facts,1);self.f.screen('purchase_confirm',facts,2)
        self.f.screen('purchase_done',{'completed':True},3)
        self.f.screen('shop',{'energy':1000},4);self.f.screen('restart',{'repeat':30},5);self.f.screen('running',now=6)
        self.assertEqual(results[0][1],'succeeded');self.assertIsNone(self.w.remote_ticket)
        self.assertEqual(self.f.store.usage('account1','persistent-session'),(1,90))
        with self.assertRaises(ValueError):self.w.check_charge({**facts,'energy':300})
    def test_remote_does_not_touch_unknown_or_emergency(self):
        self.f.rec.observation=Observation('unknown',{}, {})
        with self.assertRaises(ValueError):self.w.start_remote('x','restart',lambda *x:None)
        self.f.emergency.set()
        with self.assertRaises(ValueError):self.w.start_remote('x','restart',lambda *x:None)
        self.assertEqual(self.f.adb.taps,[])
    def test_purchase_failure_not_replayed_after_process_restart(self):
        self.commands.db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)',('dead','owner','account1','purchase',time.time()+90,'running',''))
        other=RemoteCommands(self.m,Path(self.f.temp.name)/'remote.db');self.addCleanup(other.db.close)
        self.assertEqual(other.db.execute('select status from commands').fetchone()[0],'uncertain')
        with self.assertRaises(ValueError):other.handle('owner','1번 번개구매')
    def test_remote_bad_amount_is_rejected_before_input(self):
        self.w.remote_ticket={'action':'purchase','phase':'requested'}
        with self.assertRaises(ValueError):self.w.check_charge({'energy':300,'product':'III','gain':300,'price':100,'balance':1000})
        self.assertEqual(self.f.adb.taps,[])

    def test_skill_endpoint_rejects_wrong_secret_owner_and_bot(self):
        server=SkillServer(self.commands,'s'*40,['owner'],'mybot',port=0)
        body={'bot':{'id':'mybot'},'userRequest':{'user':{'id':'owner'},'utterance':'1번 재시작'}}
        for path,owner,bot in [('/kakao/skill/wrong','owner','mybot'),('/kakao/skill/'+'s'*40,'other','mybot'),('/kakao/skill/'+'s'*40,'owner','other')]:
            body['userRequest']['user']['id']=owner;body['bot']['id']=bot
            self.assertEqual(server.handle(path,body)[1],403)
        body['userRequest']['user']['id']='owner';body['bot']['id']='mybot'
        self.assertIn('요청 접수',str(server.handle('/kakao/skill/'+'s'*40,body)[0]))
        self.assertEqual(self.commands.db.execute("select count(*) from commands where status in ('queued','running')").fetchone()[0],1)
        self.assertEqual(self.f.adb.taps,[])

class RecoveryIntervalTests(unittest.TestCase):
    def test_disabled_mail_dialog_blocks_underlying_battle_and_recovers(self):
        base=Path(__file__).parents[1]
        image=Image.open(base/'captures/charge-mail-disabled.png').convert('RGB')
        for account in ('account1','account2','account3'):
            rec=Recognizer(base/'profiles'/f'{account}.json')
            for size in ((1920,1080),(1280,720),(960,540)):
                self.assertEqual(rec.recognize(image.resize(size)).state,'charge_method')
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.w.rec=Recognizer(base/'profiles/account1.json')
        f.w.last_action='open_charge'
        with patch.object(f.adb,'capture',return_value=image):
            with patch('swmanager.engine.time.monotonic',return_value=0):f.w.pause('transition_timeout')
            f.w.tick(60);f.w.tick(62)
            self.assertFalse(f.w.paused.is_set())
            f.w.tick(64);f.w.tick(66)
        self.assertEqual(f.w.last_action,'charge_shop')
        self.assertEqual(len(f.adb.taps),1)

    def test_charge_dialog_recovery_never_retries_uncertain_purchase(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.w.operation=f.store.begin('a1','purchase','persistent-session',90,2,180)
        f.w.last_action='open_charge'
        f.rec.observation=Observation('charge_method',{}, {})
        with patch('swmanager.engine.time.monotonic',return_value=0):f.w.pause('transition_timeout')
        f.w.tick(60);f.w.tick(62)
        self.assertTrue(f.w.paused.is_set())
        self.assertEqual(f.adb.taps,[])

    def test_actual_completed_frames_resume_both_accounts_after_one_minute(self):
        base = Path(__file__).parents[1]
        for account in ('account1', 'account2'):
            with self.subTest(account=account):
                f = test_safety.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
                f.w.rec = Recognizer(base / 'profiles' / (account + '.json'))
                image = Image.open(base / 'captures' / ('complete-thirty-' + account + '.png')).convert('RGB')
                with patch.object(f.adb, 'capture', return_value=image) as capture:
                    with patch('swmanager.engine.time.monotonic', return_value=0):
                        f.w.pause('unknown_screen_persisted')
                    f.w.tick(59); self.assertEqual(capture.call_count, 0)
                    f.w.tick(60); self.assertTrue(f.w.paused.is_set())
                    f.w.tick(62); self.assertFalse(f.w.paused.is_set())
                    self.assertEqual(f.adb.taps, [])
                    f.w.tick(64); f.w.tick(66)
                    self.assertEqual(f.w.last_action, 'open_sell')
                    self.assertEqual(f.adb.taps, [[1680, 956]])

    def test_completed_text_alone_cannot_authorize_sale(self):
        base = Path(__file__).parents[1]
        rec = Recognizer(base / 'profiles/account1.json')
        image = Image.open(base / 'captures/complete-thirty-account1.png').convert('RGB')
        image.paste((0, 0, 0), tuple(rec.profile['signals']['again_button']['roi']))
        self.assertEqual(rec.recognize(image).state, 'unknown')

    def test_unknown_screen_checked_once_per_minute_then_stable_recovery(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.w.cfg['recovery_check_seconds']=60
        with patch('swmanager.engine.time.monotonic',return_value=0):f.w.pause('unknown_screen_persisted')
        f.rec.observation=Observation('unknown',{}, {})
        with patch.object(f.adb,'capture',wraps=f.adb.capture) as capture:
            f.w.tick(59);self.assertEqual(capture.call_count,0)
            f.w.tick(60);self.assertEqual(capture.call_count,1)
            f.w.tick(61);f.w.tick(119);self.assertEqual(capture.call_count,1)
            f.rec.observation=Observation('running',{}, {})
            f.w.tick(120);self.assertTrue(f.w.paused.is_set())
            f.w.tick(122);self.assertFalse(f.w.paused.is_set())
            self.assertEqual(f.adb.taps,[])

class ImageAndThreeAccountTests(unittest.TestCase):
    def test_three_account_render_includes_all_cards(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        statuses=[{'name':f'{i}번 계정','state':'running','paused':False,'progress':{'count':i,'total':30,'updated':time.time()},'restarts':0} for i in (1,2,3)]
        path=render_report(statuses,[Image.new('RGB',(1920,1080),'blue')]*3,Path(f.temp.name)/'report.png')
        with Image.open(path) as image:
            self.assertEqual(image.width,900);self.assertGreaterEqual(image.height,900)
        cfg={**f.cfg,'accounts':[dict(f.w.account,id='account'+str(i),serial='device'+str(i)) for i in (1,2,3)]}
        self.assertEqual(len(validate_config(cfg)),3)
    def test_third_profile_ready_but_not_falsely_live_verified(self):
        base=Path(__file__).parents[1];rec=Recognizer(base/'profiles/account3.json')
        self.assertFalse(rec.profile['live_verified'])
        with self.assertRaises(ValueError):rec.validate_live(True,False)
        rec.profile['live_verified']=True;rec.validate_live(True,False)
        with Image.open(base/'captures/restart-step-account2.png') as image:self.assertEqual(rec.recognize(image).state,'running')

if __name__=='__main__':unittest.main()

