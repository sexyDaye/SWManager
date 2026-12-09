import time
import unittest
from swmanager.pairing import PairingServer


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.server = PairingServer('s' * 40, 'mybot')
        self.path = '/kakao/skill/' + 's' * 40
        self.body = {'bot': {'id': 'mybot'}, 'userRequest': {
            'user': {'type': 'botUserKey', 'id': 'phone-owner'},
            'utterance': '연결 ' + self.server.code}}

    def test_phone_request_only_creates_pending_candidate(self):
        self.assertEqual(self.server.handle(self.path, self.body)[1], 200)
        self.assertEqual(self.server.pending, 'phone-owner')
        self.assertNotIn('phone-owner', self.server.users)
        self.body['userRequest']['utterance'] = '1번 번개구매'
        self.assertIn('제어하지 않습니다', self.server.handle(self.path, self.body)[0])

    def test_wrong_secret_bot_code_and_expiry_cannot_pair(self):
        self.assertEqual(self.server.handle('/wrong', self.body)[1], 403)
        self.body['bot']['id'] = 'other'
        self.assertEqual(self.server.handle(self.path, self.body)[1], 403)
        self.body['bot']['id'] = 'mybot'
        self.body['userRequest']['utterance'] = '연결 wrong'
        self.server.handle(self.path, self.body)
        self.assertIsNone(self.server.pending)
        self.server.expires = time.monotonic() - 1
        self.assertEqual(self.server.handle(self.path, self.body)[1], 403)

    def test_builder_test_and_second_candidate_are_rejected(self):
        self.body['userRequest']['params'] = {'surface': 'BuilderBotTest'}
        self.assertEqual(self.server.handle(self.path, self.body)[1], 403)
        self.body['userRequest']['params'] = {}
        self.server.handle(self.path, self.body)
        self.body['userRequest']['user']['id'] = 'other-owner'
        self.assertEqual(self.server.handle(self.path, self.body)[1], 403)
        self.assertEqual(self.server.pending, 'phone-owner')
