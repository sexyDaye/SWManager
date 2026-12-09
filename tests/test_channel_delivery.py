import json
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import test_remote_and_images as remote_tests
from swmanager.remote import SkillServer, skill_response


class ChannelDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.f=remote_tests.RemoteTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.commands=self.f.commands

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_callback_authenticated_before_command_and_no_secret_persistence(self):
        server=SkillServer(self.commands,'x'*32,['owner'],'bot')
        body={'bot':{'id':'bot'},'userRequest':{'user':{'id':'owner'},'utterance':'1번 번개충전','callbackUrl':'https://bot-api.kakao.com/test-callback'}}
        body['userRequest']['user']['id']='stranger'
        self.assertEqual(server.handle('/kakao/skill/'+'x'*32,body)[1],403)
        body['userRequest']['user']['id']='owner'
        body['userRequest']['callbackUrl']='https://attacker.example/callback'
        self.assertIn('올바른',server.handle('/kakao/skill/'+'x'*32,body)[0])
        self.assertEqual(self.commands.db.execute('select count(*) from commands').fetchone()[0],0)
        body['userRequest']['callbackUrl']='https://bot-api.kakao.com/test-callback'
        response,status=server.handle('/kakao/skill/'+'x'*32,body)
        self.assertEqual(status,200);self.assertNotIn('useCallback',response)
        self.assertIn('template',response)
        self.assertIn('아직 실행 완료가 아닙니다',str(response))
        self.assertFalse(self.commands.callbacks)
        self.assertNotIn('test-callback',str(self.commands.db.execute('select * from commands').fetchall()))

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_completion_is_queryable_without_promising_or_posting_callback(self):
        self.commands.handle('owner','1번 번개충전','https://bot-api.kakao.com/test-callback')
        cid=self.commands.db.execute("select id from commands where status='queued'").fetchone()[0]
        with patch('swmanager.remote.urllib.request.build_opener') as send:
            self.commands.finish(cid,'succeeded','1번 계정 충전 완료')
            send.assert_not_called()
        result=self.commands.handle('owner','결과 조회')
        self.assertIn('충전 완료',str(result))
        self.assertIn('결과 새로고침',str(result))

    def test_native_image_response_is_not_wrapped_as_basic_card(self):
        response={'version':'2.0','template':{'outputs':[{'simpleImage':{'imageUrl':'https://example.com/report.png','altText':'현황'}}]}}
        self.assertEqual(skill_response(response),response)

    def test_memo_send_is_disabled_even_when_called_directly(self):
        from swmanager.notify import Kakao
        with patch('swmanager.notify.post') as send:
            with self.assertRaisesRegex(ValueError,'나와의 채팅'):
                Kakao({'enabled':True}).send('현황',image_url='https://example.com/report.png')
            send.assert_not_called()


if __name__=='__main__':unittest.main()

