"""2026-11-18: both ngrok free accounts stay online at the same time.

The earlier failover moved the agent to the backup account when the primary
quota ran out, but Kakao keeps calling the one skill URL it was given (the
primary address), so the chat stayed dead. Now each account keeps its own
fixed address online; Kakao works through whichever address its skill URL
names, report images use the other account, and the status says which URL to
paste when the Kakao-facing account is exhausted.
"""
import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from swmanager.connector import Connector,TunnelQuotaError,load_env_file,QUOTA_RETRY_SECONDS

PRIMARY='https://primary-example.ngrok-free.dev'
BACKUP='https://backup-example.ngrok-free.dev'


class Failover(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory();base=Path(self.dir.name)
        (base/'manager-config.json').write_text('{}',encoding='utf-8')
        self.env=base/'ngrok.env'
        self.cfg={'_config_path':str(base/'manager-config.json'),'data_dir':str(base),
            'remote_control':{'tunnel_provider':'ngrok','public_url':PRIMARY,'backup_public_url':BACKUP}}
    def tearDown(self):self.dir.cleanup()

    def write_env(self,backup='backup-token',primary=''):
        self.env.write_text('# c\r\nNGROK_AUTHTOKEN_PRIMARY='+primary+'\r\nNGROK_AUTHTOKEN_BACKUP='+backup+'\r\n',encoding='utf-8')

    def run_slot(self,c,slot,waits_before_stop=1):
        waits=[]
        def wait(seconds):
            waits.append(seconds)
            if len(waits)>=waits_before_stop:c.stop.set();return True
            return False
        with patch.object(c.stop,'wait',side_effect=wait):c.tunnels[slot].run()
        return waits

    def test_env_file_parsing(self):
        self.write_env(primary='"p-token"')
        self.assertEqual(load_env_file(self.env),{'NGROK_AUTHTOKEN_PRIMARY':'p-token','NGROK_AUTHTOKEN_BACKUP':'backup-token'})
        self.assertEqual(load_env_file(Path(self.dir.name)/'missing.env'),{})

    def test_each_account_probes_only_its_own_address(self):
        self.write_env()
        c=Connector(self.cfg,'s');probed=[]
        c.probe=lambda url:(probed.append(url),True)[1];c.launch=Mock()
        self.run_slot(c,'primary');c.stop.clear();self.run_slot(c,'backup')
        self.assertEqual(probed,[PRIMARY,BACKUP]);c.launch.assert_not_called()

    def test_primary_quota_keeps_backup_online_and_tells_which_url_to_paste(self):
        self.write_env()
        c=Connector(self.cfg,'top-secret-value')
        c.probe=Mock(side_effect=TunnelQuotaError('ERR_NGROK_725'));c.launch=Mock()
        waits=self.run_slot(c,'primary')
        self.assertEqual(waits,[QUOTA_RETRY_SECONDS]);c.launch.assert_not_called()
        self.assertEqual(c.tunnels['primary'].quota,'ERR_NGROK_725')
        b=c.tunnels['backup'];b.online=True;b.url=BACKUP
        self.assertTrue(c.online)
        self.assertEqual(c.public_url(self.cfg['remote_control']),BACKUP)
        self.assertIn(BACKUP+' 로 바꾸면',c.status)
        self.assertNotIn('top-secret-value',c.status)

    def test_kakao_slot_follows_the_host_kakao_actually_calls(self):
        self.write_env()
        server=SimpleNamespace(last_host=None)
        c=Connector(self.cfg,'s',server)
        self.assertEqual(c.kakao_slot(),'primary')
        server.last_host='backup-example.ngrok-free.dev'
        self.assertEqual(c.kakao_slot(),'backup')
        # Images go through the account Kakao does not call, keeping its quota.
        for slot,url in (('primary',PRIMARY),('backup',BACKUP)):
            c.tunnels[slot].online=True;c.tunnels[slot].url=url
        self.assertEqual(c.public_url(self.cfg['remote_control']),PRIMARY)
        c.tunnels['primary'].quota='ERR_NGROK_725'
        self.assertEqual(c.public_url(self.cfg['remote_control']),BACKUP)
        self.assertNotIn('바꾸면',c.status)   # Kakao already uses the healthy account

    def test_configured_slot_is_used_before_any_request_arrives(self):
        self.cfg['remote_control']['kakao_skill_slot']='backup'
        c=Connector(self.cfg,'s',SimpleNamespace(last_host=None))
        self.assertEqual(c.kakao_slot(),'backup')

    def test_no_backup_token_leaves_backup_idle_without_launch(self):
        self.write_env(backup='')
        c=Connector(self.cfg,'s');c.probe=Mock();c.launch=Mock()
        waits=self.run_slot(c,'backup')
        self.assertEqual(waits,[30]);c.probe.assert_not_called();c.launch.assert_not_called()
        self.assertIn('백업 미설정',c.tunnels['backup'].status)

    def test_backup_launch_uses_backup_token_url_and_own_config(self):
        self.write_env()
        (Path(self.dir.name)/'tools').mkdir();(Path(self.dir.name)/'tools/ngrok.exe').write_bytes(b'')
        c=Connector(self.cfg,'s')
        with patch('swmanager.connector.subprocess.Popen') as popen,patch('swmanager.connector.subprocess.CREATE_NO_WINDOW',0,create=True):
            self.assertEqual(c.launch(self.cfg['remote_control'],'backup',c.tunnels['backup']),BACKUP)
        args,kwargs=popen.call_args
        self.assertIn(BACKUP,args[0]);self.assertEqual(kwargs['env']['NGROK_AUTHTOKEN'],'backup-token')
        self.assertNotIn('backup-token',str(args))
        self.assertTrue(any(str(a).endswith('ngrok-agent-backup.json') for a in args[0]))
        self.assertIs(c.tunnels['backup'].process,popen.return_value)

    def test_primary_token_from_env_overrides_vault(self):
        self.write_env(primary='env-primary')
        c=Connector(self.cfg,'s')
        with patch('swmanager.connector.vault') as v:
            self.assertEqual(c.token_for('primary'),'env-primary');v.assert_not_called()

    def test_new_month_clears_quota_block(self):
        self.write_env()
        c=Connector(self.cfg,'s');t=c.tunnels['primary'];t.quota='ERR_NGROK_725';t.quota_month='2000-01'
        c.probe=Mock(return_value=True);c.launch=Mock()
        self.run_slot(c,'primary')
        self.assertIsNone(t.quota);c.probe.assert_called_with(PRIMARY)

    def test_agent_exit_retries_the_same_account(self):
        self.write_env()
        c=Connector(self.cfg,'s');c.probe=Mock(side_effect=OSError('down'))
        def launch(remote,slot,tunnel):
            tunnel.process=Mock();tunnel.process.poll.return_value=1;return c.url_for(remote,slot)
        c.launch=launch
        waits=self.run_slot(c,'primary',waits_before_stop=2)
        self.assertEqual(waits,[60,30]);self.assertEqual(c.tunnels['primary'].launch_failures,1)
        self.assertIn('ngrok 연결 실패',c.tunnels['primary'].status)


if __name__=='__main__':unittest.main()
