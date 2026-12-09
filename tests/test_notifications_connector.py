import json
import tempfile
import time
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch, MagicMock
from PIL import Image
from swmanager.store import Store
from swmanager.notify import Notifier
from swmanager.reports import pause_text, format_report
from swmanager.connector import Connector, fixed_url
from swmanager.vision import Recognizer


class Notifications(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/'ledger.db')
        self.addCleanup(self.store.db.close)
        self.notifier = Notifier(self.store, {'enabled':False, 'alert_delay_seconds':0})
        self.notifier.channel_sender = MagicMock()
        self.status = {'paused':True, 'pause_event_id':'current'}
        self.notifier.status_provider = lambda a:self.status

    def data(self):
        return {'kind':'management_pause','reason':'adb_disconnected','name':'1번 계정','time':datetime.now(timezone.utc).isoformat()}

    def test_recovered_or_previous_episode_is_discarded(self):
        self.assertTrue(self.notifier.current('current','a1',self.data()))
        self.status['paused']=False
        self.assertFalse(self.notifier.current('current','a1',self.data()))
        self.status.update(paused=True,pause_event_id='new')
        self.assertFalse(self.notifier.current('current','a1',self.data()))

    def test_old_event_and_malformed_audit_never_send(self):
        old=self.data();old['time']=(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()
        self.assertFalse(self.notifier.current('current','a1',old))
        data={'kind':'legacy_purchase_baseline_restored'}
        eid=self.store.event('a1',data);self.notifier.submit(eid,'a1',data)
        self.assertTrue(self.notifier.queue.empty())
        self.assertEqual(self.store.db.execute('select notification from events where id=?',(eid,)).fetchone()[0],'audit_only')

    def test_startup_discards_old_queue_but_preserves_new_incident(self):
        old=self.store.event('a1',self.data())
        data=self.data();new=self.store.event('a1',data)
        self.status['pause_event_id']=new
        self.notifier.submit(new,'a1',data);self.notifier.start()
        deadline=time.time()+2
        while not self.notifier.channel_sender.called and time.time()<deadline:time.sleep(.01)
        self.notifier.stop.set();self.notifier.thread.join(2)
        self.assertEqual(self.notifier.channel_sender.call_count,1)
        self.assertEqual(self.store.db.execute('select notification from events where id=?',(old,)).fetchone()[0],'superseded')

    def test_simple_pause_message_and_three_accounts(self):
        text=pause_text(self.data(),'account1')
        self.assertNotIn('None',text);self.assertNotIn('T18:',text)
        self.assertIn('자동 관리 대기',text)
        statuses=[dict(name=f'{i}번 계정',state='running',paused=i==2,progress={},last_seen=time.time(),energy=300) for i in (1,2,3)]
        text=format_report(statuses)
        for i in (1,2,3):self.assertIn(f'{i}번 계정',text)
        self.assertIn('게임 화면 확인 필요',text)
        self.assertLessEqual(len(text),1000)


class ConnectorTests(unittest.TestCase):
    def test_temporary_or_invalid_url_rejected(self):
        for url in ('https://x.trycloudflare.com','http://x.ngrok.app','https://u:p@x.ngrok.app','https://x.ngrok.app/path'):
            with self.assertRaises(ValueError):fixed_url(url)
        self.assertEqual(fixed_url('https://demo.ngrok.app/'),'https://demo.ngrok.app')

    def test_token_is_not_in_config_arguments_or_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);(base/'tools').mkdir();(base/'tools/ngrok.exe').touch()
            cfg={'_config_path':str(base/'config.json'),'data_dir':tmp}
            connector=Connector(cfg,'skill-secret')
            keyring=MagicMock();keyring.get_password.return_value='private-token'
            tunnel=connector.tunnels['primary']
            with patch('swmanager.connector.vault',return_value=keyring),patch('swmanager.connector.subprocess.Popen') as launch:
                connector.launch({'public_url':'https://demo.ngrok.app'},'primary',tunnel)
            args,kwargs=launch.call_args
            self.assertNotIn('private-token',str(args))
            self.assertEqual(kwargs['env']['NGROK_AUTHTOKEN'],'private-token')
            self.assertNotIn('private-token',(base/'ngrok-agent-primary.json').read_text())
            self.assertIn('--inspect=false',args[0])
            tunnel.terminate_owned()
            tunnel.process=None

    def test_authenticated_existing_tunnel_reused_without_duplicate_launch(self):
        c=Connector({'remote_control':{'tunnel_provider':'ngrok','public_url':'https://demo.ngrok.app'}},'installation-secret')
        c.launch=MagicMock();c.probe=MagicMock(return_value=True)
        def stop_after_probe(seconds):
            self.assertTrue(c.online);c.stop.set();return True
        with patch.object(c.stop,'wait',side_effect=stop_after_probe):c.tunnels['primary'].run()
        c.launch.assert_not_called();c.probe.assert_called_once_with('https://demo.ngrok.app')

    def test_failed_existing_endpoint_probe_launches_owned_tunnel(self):
        c=Connector({'remote_control':{'tunnel_provider':'ngrok','public_url':'https://demo.ngrok.app'}},'installation-secret')
        c.probe=MagicMock(side_effect=OSError('unavailable'))
        def launch(remote,slot,tunnel):c.stop.set();return remote['public_url']
        c.launch=MagicMock(side_effect=launch)
        c.tunnels['primary'].run();c.launch.assert_called_once();self.assertFalse(c.online)

    def test_five_digit_crystals_in_all_account_profiles_and_resolutions(self):
        root=Path(__file__).parents[1]
        with Image.open(root/'captures/account2-shop-failed.png') as image:
            for account in (1,2,3):
                rec=Recognizer(root/f'profiles/account{account}.json')
                for size in ((960,540),(1280,720),(1920,1080),(2560,1440)):
                    o=rec.recognize(image.resize(size,Image.Resampling.LANCZOS))
                    self.assertEqual(o.state,'shop')
                    self.assertEqual(o.facts.get('balance'),'33226')
                    self.assertEqual(o.facts.get('energy'),'93')
