import io,unittest,urllib.error
from unittest.mock import Mock,patch
from swmanager.connector import Connector,TunnelQuotaError,HEALTH_INTERVAL_SECONDS,QUOTA_RETRY_SECONDS

class QuotaStatus(unittest.TestCase):
    def connector(self):
        return Connector({'remote_control':{'tunnel_provider':'ngrok','public_url':'https://test.ngrok.app'}},'test-secret')

    def test_quota_header_and_page_are_reported_without_secret_or_html(self):
        for code in ('ERR_NGROK_725','ERR_NGROK_727'):
            for header in (True,False):
                c=self.connector()
                exc=urllib.error.HTTPError('secret-url',403,'blocked',
                    {'ngrok-error-code':code} if header else {},io.BytesIO(('private-html '+code).encode()))
                with patch('swmanager.connector.urllib.request.urlopen',side_effect=exc):
                    with self.assertRaises(TunnelQuotaError) as result:c.probe('https://test.ngrok.app')
                self.assertEqual(result.exception.code,code)
                self.assertIn('한도 소진',str(result.exception))
                self.assertNotIn('test-secret',str(result.exception));self.assertNotIn('private-html',str(result.exception))

    def test_quota_does_not_launch_replacement_tunnels_or_claim_online(self):
        c=self.connector();c.probe=Mock(side_effect=TunnelQuotaError('ERR_NGROK_725'));c.launch=Mock()
        def stop(seconds):
            self.assertEqual(seconds,QUOTA_RETRY_SECONDS);c.stop.set();return True
        with patch.object(c.stop,'wait',side_effect=stop):c.tunnels['primary'].run()
        c.launch.assert_not_called();self.assertFalse(c.online);self.assertIn('데이터 전송량',c.status)

    def test_linked_tunnel_uses_one_minute_health_and_keeps_quota_reason(self):
        c=self.connector();c.probe=Mock(side_effect=[True,TunnelQuotaError('ERR_NGROK_725')]);c.launch=Mock()
        waits=[]
        def wait(seconds):
            waits.append(seconds)
            if len(waits)==2:c.stop.set();return True
            return False
        with patch.object(c.stop,'wait',side_effect=wait):c.tunnels['primary'].run()
        self.assertEqual(waits,[60,QUOTA_RETRY_SECONDS]);self.assertEqual(c.probe.call_count,2)
        c.launch.assert_not_called();self.assertIn('한도 소진',c.status);self.assertFalse(c.online)

    def test_other_http_errors_are_not_misreported_as_quota(self):
        c=self.connector();exc=urllib.error.HTTPError('url',502,'gateway',{},io.BytesIO(b'Bad gateway'))
        with patch('swmanager.connector.urllib.request.urlopen',side_effect=exc):
            with self.assertRaises(urllib.error.HTTPError):c.probe('https://test.ngrok.app')
        self.assertEqual(HEALTH_INTERVAL_SECONDS,60)
