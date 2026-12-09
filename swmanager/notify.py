import json
import logging
import queue
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from .reports import pause_text
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from .store import timestamp

LOG = logging.getLogger('swmanager')
SERVICE = 'SummonersWindowsMouseManager'


class ApiError(Exception):
    def __init__(self, status, code=None, detail='', required_scopes=None):
        self.status = status
        self.code = code
        self.detail = detail
        self.required_scopes = required_scopes or []
        suffix = f' / {code}' if code is not None else ''
        super().__init__(f'Kakao HTTP {status}{suffix}' + (f'\n{detail}' if detail else ''))


def post(url, data, token=None):
    headers = {'Content-Type': 'application/x-www-form-urlencoded;charset=utf-8'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read(8192))
            detail = str(body.get('msg') or body.get('error_description') or '')[:400]
            for key in ('client_secret', 'code', 'refresh_token', 'access_token'):
                value = data.get(key)
                if value:
                    detail = detail.replace(str(value), '[redacted]')
            if token:
                detail = detail.replace(token, '[redacted]')
            code = body.get('code', body.get('error_code', body.get('error')))
            scopes = body.get('required_scopes', [])
        except (ValueError, TypeError, AttributeError):
            code, detail, scopes = None, '서버가 JSON 오류 정보를 반환하지 않았습니다.', []
        raise ApiError(exc.code, code, detail, scopes) from None
    except Exception:
        raise ApiError(0) from None


def vault():
    import keyring
    if sys.platform == 'win32':
        from keyring.backends.Windows import WinVaultKeyring
        keyring.set_keyring(WinVaultKeyring())
    elif 'SecretService' not in type(keyring.get_keyring()).__module__:
        raise ValueError('OS secure credential storage unavailable; no plaintext fallback')
    return keyring


class Kakao:
    def __init__(self, config):
        self.config = config
        self.lock = threading.Lock()

    def save(self, result, previous=None):
        merged = {**(previous or {}), **result}
        if 'access_token' not in merged or 'refresh_token' not in merged:
            raise ValueError('OAuth token response missing required tokens')
        merged['expires_at'] = time.time() + result.get('expires_in', 0)
        vault().set_password(SERVICE, 'oauth', json.dumps(merged))

    def load(self):
        raw = vault().get_password(SERVICE, 'oauth')
        if not raw:
            raise ValueError('Kakao login required')
        return json.loads(raw)

    def token(self, force=False):
        with self.lock:
            saved = self.load()
            if force or time.time() + 60 >= saved.get('expires_at', 0):
                data = {'grant_type': 'refresh_token', 'client_id': self.config['client_id'],
                        'refresh_token': saved['refresh_token']}
                secret = vault().get_password(SERVICE, 'client_secret')
                if secret:
                    data['client_secret'] = secret
                result = post('https://kauth.kakao.com/oauth/token', data)
                self.save(result, saved)
                saved = self.load()
            return saved['access_token']

    def login(self):
        url = self.config['redirect_uri']
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost'} or not parsed.port:
            raise ValueError('Use a registered localhost HTTP redirect URI with explicit port')
        state = secrets.token_urlsafe(32)
        found = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                target = urllib.parse.urlparse(self.path)
                params = urllib.parse.parse_qs(target.query)
                if target.path != parsed.path or params.get('state') != [state]:
                    self.send_response(400)
                    self.end_headers()
                    return
                found.update(params)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'Login received. Return to Summoners Manager.')

            def log_message(self, *args):
                pass  # Authorization code never appears in HTTP logs.

        with HTTPServer(('127.0.0.1', parsed.port), Handler) as server:
            server.timeout = 1
            webbrowser.open('https://kauth.kakao.com/oauth/authorize?' + urllib.parse.urlencode({
                'client_id': self.config['client_id'], 'redirect_uri': url,
                'response_type': 'code', 'scope': 'talk_message', 'state': state}))
            deadline = time.monotonic() + 180
            while not found and time.monotonic() < deadline:
                server.handle_request()
        if not found.get('code'):
            raise ValueError('OAuth login cancelled or timed out')
        data = {'grant_type': 'authorization_code', 'client_id': self.config['client_id'],
                'redirect_uri': url, 'code': found['code'][0]}
        secret = vault().get_password(SERVICE, 'client_secret')
        if secret:
            data['client_secret'] = secret
        self.save(post('https://kauth.kakao.com/oauth/token', data))

    def send(self, text, image_url=None, image_size=None):
        raise ValueError('나와의 채팅 전송은 종료되었습니다. 카카오 채널에서 확인해 주세요.')


class Notifier:
    def __init__(self, store, config):
        self.store, self.config = store, config
        self.queue = queue.Queue()
        self.stop = threading.Event()
        self.kakao = None
        self.channel_sender = None
        self.seen = set()
        self.last_delivery = '채널 전용 · 선제 알림 Event API 연결 필요'
        self.image_bridge = None
        self.status_provider = None
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        for eid, account, when, raw in self.store.queued_events():
            # A reboot does not make yesterday's failure a current incident.
            if eid not in self.seen:
                self.store.notify_status(eid, 'superseded')
        self.thread.start()

    def submit(self, eid, account, data):
        if data.get('kind') not in {None, 'management_pause', 'progress_report'} or (data.get('kind') != 'progress_report' and not data.get('reason')):
            self.store.notify_status(eid, 'audit_only')
            return
        # One event per pause episode; retries keep the same event ID.
        if eid not in self.seen:
            self.seen.add(eid)
            self.queue.put((eid, account, {**data, 'time': data.get('time', timestamp())}))
        if data.get('kind') == 'progress_report':
            return
        LOG.info('Management notification queued for %s', account)

    def current(self, eid, account, data):
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(data['time'])).total_seconds()
        except (ValueError, TypeError, KeyError):
            return False
        if age > 120 or age < -10:
            return False
        if data.get('kind') == 'progress_report':
            return True
        if self.status_provider:
            status = self.status_provider(account)
            return bool(status and status['paused'] and status.get('pause_event_id') == eid)
        return True

    def run(self):
        while not self.stop.is_set():
            try:
                eid, account, data = self.queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if data.get('kind') != 'progress_report' and self.status_provider:
                # Give automatic recovery one complete reconnect interval before alerting.
                transient = data.get('reason') in {'adb_disconnected', 'unresolved_operation_after_restart', 'unknown_screen_persisted', 'transition_timeout', 'loading_timeout'}
                delay = self.config.get('alert_delay_seconds', 75) if transient else 0
                age = (datetime.now(timezone.utc) - datetime.fromisoformat(data['time'])).total_seconds()
                if age < delay:
                    if self.stop.wait(min(1, delay - age)): break
                    self.queue.put((eid, account, data))
                    continue
            if not self.current(eid, account, data):
                self.store.notify_status(eid, 'superseded')
                continue
            if not self.channel_sender:
                self.store.notify_status(eid, 'channel_available')
                self.last_delivery = '채널에서 확인 가능 · 선제 알림 Event API 미연결'
                continue
            text = data.get('text') if data.get('kind') == 'progress_report' else pause_text(data, account)
            self.store.notify_status(eid, 'sending')
            try:
                self.channel_sender(eid, text)
                self.store.notify_status(eid, 'channel_sent')
                self.last_delivery = time.strftime('%H:%M:%S') + ' 채널 전송 성공'
            except Exception as exc:
                # Never fall back to My Chatroom or retry an uncertain paid request.
                self.store.notify_status(eid, 'channel_uncertain' if isinstance(exc,ApiError) and (exc.status == 0 or exc.status >= 500) else 'channel_failed')
                self.last_delivery = '채널 자동 발송 실패 · 채널 알림 메뉴에서 확인 가능'
                LOG.warning('Channel delivery unavailable; event retained without memo fallback')
