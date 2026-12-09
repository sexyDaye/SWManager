"""SWC 챌린지 / SWC 스페셜배틀 — 제거됨 (2026-12-09, v1.2.0).

사용자 2026-12-09: "SWC챌린지는 이제 사라져서 필요없는기능이라 빼고 다음에 SWC챌린지 열리면 활용하게 백업파일형태로 빼고
관리자 기능상에선 제거해줘". 실제 구현(챌린지·SWC 모드 엔진 rta_challenge, 프로필·템플릿, 시험, 설계 21·22)은
`archive/swc-challenge-20261209.zip`과 git 태그 `archive/swc-challenge`에 있다. 복구 방법: archive/README.md.

이 모듈은 관리자 나머지 코드가 쓰던 인터페이스만 남긴 '꺼진' 대체물이다. 아무 입력도 하지 않고, 요청은 거절한다.
예전 실행이 남긴 `manual_pause=challenge_owned`는 시작 시 풀어 일반 관리로 돌려보낸다.
"""
import logging
import threading

LOG = logging.getLogger('swmanager')
REMOVED = 'SWC 챌린지·SWC 스페셜배틀 기능은 v1.2.0에서 제거되었습니다(보관본: archive/swc-challenge-20261209.zip).'


class ChallengeService:
    def __init__(self, worker):
        self.w = worker
        self.task = {}
        self.abort = threading.Event()
        self.thread = None
        self.next_request = None
        self.manager = None

    active = property(lambda self: False)
    mode = property(lambda self: 'challenge')

    def save(self):
        pass

    def summary(self, mode=None):
        return {'enabled': False, 'mode': mode or 'challenge', 'removed': True}

    def mode_screen(self, image, mode=None):
        return False

    def defer(self, cid, action, callback, **kw):
        return False

    def request(self, cid=None, callback=None, mode='challenge'):
        raise ValueError(REMOVED)

    def stop(self, cid=None, callback=None):
        if callback:
            callback(cid, 'succeeded', REMOVED)

    def activate(self, cid=None, callback=None, *, restoring=False):
        if callback:
            callback(cid, 'failed', REMOVED)

    def restore(self):
        w = self.w
        try:
            if w.store.flag(w.id, 'challenge_task'):
                w.store.flag(w.id, 'challenge_task', {})
            if w.store.flag(w.id, 'manual_pause') == 'challenge_owned':
                w.store.flag(w.id, 'manual_pause', False)
                LOG.info('%s old challenge ownership released (feature removed)', w.id)
        except Exception:
            LOG.exception('%s challenge cleanup failed', getattr(w, 'id', '?'))
