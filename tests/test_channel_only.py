import json, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import Mock, patch
from swmanager.notify import Notifier
from swmanager.store import Store
from swmanager.reports import pause_text
from swmanager.channel_events import ChannelEvents
import test_remote_and_images

class ChannelOnlyTests(unittest.TestCase):
    def test_no_memo_even_if_legacy_enabled_and_channel_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'ledger.db')
            n=Notifier(store,{'enabled':True})
            self.assertIsNone(n.kakao)
            eid=store.event('all',{'kind':'progress_report','text':'現況'})
            with patch('swmanager.notify.Kakao.send') as memo:
                n.submit(eid,'all',{'kind':'progress_report','text':'현황'})
                n.start()
                deadline=time.time()+2
                while n.last_delivery.startswith('채널 전용') and time.time()<deadline:time.sleep(.01)
                n.stop.set();n.thread.join(2)
                memo.assert_not_called()
            self.assertEqual(store.db.execute('select notification from events where id=?',(eid,)).fetchone()[0],'channel_available')
            store.db.close()

    def test_shortage_uses_balance_and_never_mentions_game_stopped(self):
        for n in (1,2,3):
            text=pause_text({'name':f'{n}번 계정','reason':'Insufficient crystals','recognition':{'facts':{'balance':'27'}}})
            self.assertIn('크리스탈 27개',text);self.assertIn('90개',text);self.assertNotIn('Insufficient',text)

    def test_paid_endpoint_disabled_until_explicit_approval(self):
        with patch('swmanager.channel_events.urllib.request.build_opener') as network:
            with self.assertRaises(ValueError):ChannelEvents({'enabled':True},{'bot_id':'bot'}).send('a'*32,'text')
            network.assert_not_called()

    def test_channel_alert_button_and_shortage_lookup(self):
        fixture=test_remote_and_images.RemoteTests();fixture.setUp()
        try:
            w=fixture.w;w.reason='Insufficient crystals';w.paused.set();w.frame={'facts':{'balance':'27'}}
            text=fixture.commands.handle('owner','알림 확인')
            self.assertIn('크리스탈 27개',text)
            self.assertNotIn('나와의 채팅',fixture.commands.handle('owner','도움말'))
        finally:fixture.doCleanups()

    def test_event_api_verifies_delivery_and_never_posts_twice(self):
        from types import SimpleNamespace
        for final,success in (({'status':'ALL SUCCESS','successCount':1},True),({'status':'1 FAIL','successCount':0},False)):
            calls=[]
            responses=iter([{'status':'SUCCESS','taskId':'task-123'},final])
            class Response:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self,size):return json.dumps(next(responses)).encode()
            def open_request(request,timeout):calls.append(request);return Response()
            keyring=Mock();keyring.get_password.return_value='fake-key'
            with patch('swmanager.channel_events.vault',return_value=keyring),patch('swmanager.channel_events.urllib.request.build_opener',return_value=SimpleNamespace(open=open_request)):
                sender=ChannelEvents({'enabled':True,'billing_approved':True,'event_name':'manager_notification'},{'bot_id':'bot','allowed_user_ids':['owner']})
                if success:sender.send('a'*32,'status')
                else:
                    with self.assertRaises(ValueError):sender.send('a'*32,'status')
            self.assertEqual([r.method for r in calls],['POST','GET'])
            payload=json.loads(calls[0].data)
            self.assertEqual(payload['user'],[{'type':'botUserKey','id':'owner'}])
            self.assertEqual(payload['params']['notification_id'],'a'*32)
