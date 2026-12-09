"""Temporary enrollment endpoint. Never exposes any game control commands."""
import hmac
import secrets
import threading
import time
from types import SimpleNamespace
from .remote import SkillServer


class PairingServer(SkillServer):
    def __init__(self, secret, bot_id, port=8792):
        inert = SimpleNamespace(stop=threading.Event(), start=lambda: None)
        super().__init__(inert, secret, ['pairing-only'], bot_id, port)
        self.code = secrets.token_hex(5)
        self.expires = time.monotonic() + 600
        self.pending = None
        self.pair_lock = threading.Lock()

    def handle(self, path, body):
        if not hmac.compare_digest(path, '/kakao/skill/' + self.secret):
            return '인증 실패', 403
        try:
            request = body['userRequest']
            user = request['user']
            if body['bot']['id'] != self.bot_id:
                return '봇 인증 실패', 403
            if user.get('type') != 'botUserKey' or not isinstance(user.get('id'), str) or not 1 <= len(user['id']) <= 70:
                return '올바른 사용자 정보가 아닙니다', 400
            if request.get('params', {}).get('surface') == 'BuilderBotTest':
                return '테스트 창 대신 본인 휴대폰 카카오톡에서 연결해 주세요', 403
            if time.monotonic() > self.expires:
                return '연결 시간이 지났습니다. PC에서 연결을 다시 시작해 주세요', 403
            if not hmac.compare_digest(request['utterance'].strip().encode('utf-8'), ('연결 ' + self.code).encode('utf-8')):
                return 'PC에 표시된 연결 문구를 입력해 주세요. 연결 중에는 게임을 제어하지 않습니다.', 200
            with self.pair_lock:
                if self.pending and self.pending != user['id']:
                    return '이미 연결 확인을 기다리는 사용자가 있습니다', 403
                self.pending = user['id']
            return 'PC에서 본인 연결 확인 버튼을 눌러주세요. 아직 제어 권한은 부여되지 않았습니다.', 200
        except (KeyError, TypeError, AttributeError):
            return '올바른 챗봇 요청이 아닙니다', 400
