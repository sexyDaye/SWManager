"""Manager-owned fixed HTTPS tunnel; vault token never enters arguments or logs."""
import json
import logging
import os
import subprocess
import threading
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import urlparse
from .notify import SERVICE, vault

LOG=logging.getLogger(__name__)
HEALTH_INTERVAL_SECONDS=60
ENV_FILE='ngrok.env'


def load_env_file(path):
    """Read KEY=VALUE lines from the user-edited ngrok.env; values never reach logs."""
    values={}
    try:text=Path(path).read_text(encoding='utf-8-sig')
    except OSError:return values
    for line in text.splitlines():
        line=line.strip()
        if not line or line.startswith('#') or '=' not in line:continue
        key,value=line.split('=',1)
        values[key.strip()]=value.strip().strip('"').strip("'")
    return values


def month_key():
    # ngrok free quotas reset monthly.
    import time
    return time.strftime('%Y-%m',time.gmtime())

class TunnelQuotaError(ValueError):
    def __init__(self,code):
        self.code=code
        label='데이터 전송량' if code=='ERR_NGROK_725' else '요청 횟수'
        super().__init__('카톡 연결 차단 · 월간 '+label+' 한도 소진 · ngrok 한도 확인 필요')


def fixed_url(value):
    value = value.strip().rstrip('/')
    parsed = urlparse(value)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.port or parsed.path or parsed.query or parsed.fragment
            or parsed.hostname.endswith('.trycloudflare.com')):
        raise ValueError('ngrok 계정에 배정된 고정 HTTPS 주소를 입력해 주세요.')
    return value


SLOTS=('primary','backup')
SLOT_NAMES={'primary':'기본','backup':'백업'}
QUOTA_RETRY_SECONDS=1800


class Tunnel:
    """One ngrok account/agent. Both accounts run at the same time (2026-11-18).

    Kakao calls exactly one fixed skill URL. Switching the agent to the backup
    account (previous design) could never help while Kakao still called the
    exhausted primary address, so each account now keeps its own address online
    and the user points the Kakao skill at whichever account has quota left.
    """

    def __init__(self, owner, slot):
        self.owner, self.slot = owner, slot
        self.process = None
        self.online = False
        self.quota = None
        self.quota_month = None
        self.url = None
        self.status = '연결 준비 중'
        self.launch_failures = 0
        self.thread = threading.Thread(target=self.run, daemon=True, name='kakao-tunnel-' + slot)

    @property
    def usable(self):
        return self.online and not self.quota

    def run(self):
        owner = self.owner
        while not owner.stop.is_set():
            retry_seconds = 30
            remote = dict(owner.cfg.get('remote_control', {}))
            if remote.get('tunnel_provider') != 'ngrok':
                owner.stop.wait(2)
                continue
            if self.slot == 'backup' and not owner.has_backup(remote):
                self.status = '백업 미설정 (ngrok.env·backup_public_url)'
                owner.stop.wait(30)
                continue
            if self.quota and self.quota_month != month_key():
                # ngrok free quotas reset monthly.
                self.quota = None
                LOG.warning('Kakao tunnel %s: new month, quota block cleared', self.slot)
            try:
                url = owner.url_for(remote, self.slot)
                self.url = url
                # A previous manager can leave its tunnel alive after a forced
                # restart. Reuse it only when this installation's secret proves
                # that the public endpoint reaches the current local server.
                try: linked = owner.probe(url)
                except TunnelQuotaError: raise
                except Exception: linked = False
                if linked:
                    self.online = True;self.quota = None;self.launch_failures = 0
                    self.status = '연결됨'
                    while not owner.stop.wait(HEALTH_INTERVAL_SECONDS):
                        try: self.online = owner.probe(url)
                        except TunnelQuotaError: raise
                        except Exception: self.online = False
                        if not self.online: break
                    continue
                owner.launch(remote, self.slot, self)
                self.status = '고정 HTTPS 연결 중'
                while not owner.stop.wait(HEALTH_INTERVAL_SECONDS):
                    if self.process is None or self.process.poll() is not None:
                        self.launch_failures += 1
                        raise ValueError('ngrok 연결 실패 · 토큰·고정 주소 확인 필요 (30초 뒤 재시도)')
                    try:
                        self.online = owner.probe(url)
                    except TunnelQuotaError: raise
                    except Exception:
                        self.online = False
                    if self.online:
                        self.launch_failures = 0;self.quota = None
                    self.status = '연결됨' if self.online else '인터넷 연결 대기 · 자동 재연결 중'
            except TunnelQuotaError as exc:
                self.quota = exc.code;self.quota_month = month_key()
                self.status = str(exc)
                retry_seconds = QUOTA_RETRY_SECONDS
                LOG.warning('Kakao tunnel quota blocked (%s): %s', self.slot, exc.code)
            except ValueError as exc:
                self.status = str(exc)
            except Exception:
                self.status = 'HTTPS 연결 실패 · 30초 뒤 자동 재시도'
            finally:
                self.online = False
                self.terminate_owned()
            owner.stop.wait(retry_seconds)

    def terminate_owned(self):
        process = self.process
        if process and process.poll() is None:
            process.terminate()
            try: process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=5)
        self.process = None


class Connector:
    def __init__(self, cfg, secret, skill_server=None):
        self.cfg, self.secret = cfg, secret
        self.skill_server = skill_server
        self.stop = threading.Event()
        self.tunnels = {slot: Tunnel(self, slot) for slot in SLOTS}

    def start(self):
        for tunnel in self.tunnels.values():
            tunnel.thread.start()

    # ---- shared helpers -------------------------------------------------
    def probe(self, url):
        request = urllib.request.Request(url + '/kakao/skill/' + self.secret,
                                        headers={'ngrok-skip-browser-warning': '1'})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.loads(response.read(1024)) == {'alive': True}
        except urllib.error.HTTPError as exc:
            code=exc.headers.get('ngrok-error-code','') if exc.headers else ''
            if code not in {'ERR_NGROK_725','ERR_NGROK_727'}:
                # Older agents put the same provider code only in the error page.
                body=exc.read(32768).decode('utf8',errors='replace')
                code=next((v for v in ('ERR_NGROK_725','ERR_NGROK_727') if v in body),'')
            if code:raise TunnelQuotaError(code) from None
            raise

    def env(self):
        base = self.cfg.get('_config_path')
        return load_env_file(Path(base).parent / ENV_FILE) if base else {}

    def token_for(self, slot):
        env = self.env()
        if slot == 'backup':
            return env.get('NGROK_AUTHTOKEN_BACKUP', '')
        return env.get('NGROK_AUTHTOKEN_PRIMARY', '') or vault().get_password(SERVICE, 'ngrok_authtoken')

    def url_for(self, remote, slot):
        return fixed_url(remote.get('backup_public_url' if slot == 'backup' else 'public_url', ''))

    def has_backup(self, remote):
        try:
            return bool(self.url_for(remote, 'backup')) and bool(self.token_for('backup'))
        except Exception:
            return False

    def launch(self, remote, slot, tunnel):
        token = self.token_for(slot)
        if not token:
            raise ValueError('ngrok 백업 토큰 입력 필요 · ngrok.env 확인' if slot == 'backup' else 'ngrok 인증 토큰 입력 필요')
        url = self.url_for(remote, slot)
        base = Path(self.cfg['_config_path']).parent
        executable = base / 'tools/ngrok.exe'
        if not executable.is_file():
            raise ValueError('ngrok 실행파일이 없습니다')
        # One explicit config per account isolates the two agents from each other
        # and from other ngrok projects.
        path = Path(self.cfg['data_dir']) / f'ngrok-agent-{slot}.json'
        path.write_text(json.dumps({'version': '3', 'agent': {'web_addr': False}}), encoding='utf-8')
        env = dict(os.environ, NGROK_AUTHTOKEN=token)
        tunnel.process = subprocess.Popen([str(executable), 'http', f"http://127.0.0.1:{remote.get('port', 8791)}",
            '--url', url, '--config', str(path), '--inspect=false', '--log=false'],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        return url

    # ---- state used by the manager -------------------------------------
    def kakao_slot(self):
        """The account Kakao actually calls: learned from the last skill request's
        Host, else the configured remote_control.kakao_skill_slot (default primary)."""
        remote = self.cfg.get('remote_control', {})
        host = getattr(self.skill_server, 'last_host', None)
        if host:
            for slot in SLOTS:
                try:
                    if urlparse(self.url_for(remote, slot)).hostname == host:return slot
                except ValueError:
                    pass
        slot = remote.get('kakao_skill_slot', 'primary')
        return slot if slot in SLOTS else 'primary'

    @property
    def online(self):
        return any(t.usable for t in self.tunnels.values())

    @property
    def active(self):
        return self.image_slot() or self.kakao_slot()

    @property
    def active_url(self):
        slot = self.image_slot()
        return self.tunnels[slot].url if slot else None

    def image_slot(self):
        """Report images are the large transfers. Serve them through the account
        Kakao does not call, so the skill account keeps its quota for replies."""
        kakao = self.kakao_slot()
        other = 'backup' if kakao == 'primary' else 'primary'
        for slot in (other, kakao):
            if self.tunnels[slot].usable:return slot
        return None

    def public_url(self, remote):
        """Address currently reachable from outside (used for report image links)."""
        return self.active_url or remote.get('public_url', '')

    @property
    def status(self):
        kakao = self.kakao_slot()
        parts = []
        for slot in SLOTS:
            t = self.tunnels[slot]
            mark = ' (카톡 사용 중)' if slot == kakao else ''
            parts.append(f"{SLOT_NAMES[slot]}{mark}: {t.status}")
        text = ' / '.join(parts)
        k = self.tunnels[kakao]
        other = self.tunnels['backup' if kakao == 'primary' else 'primary']
        if k.quota and other.usable and other.url:
            text += (' · 카톡이 쓰는 ' + SLOT_NAMES[kakao] + ' 주소가 한도 소진 → 카카오 스킬 URL의 주소를 '
                     + other.url + ' 로 바꾸면 바로 동작')
        return text

    def close(self):
        self.stop.set()
        for tunnel in self.tunnels.values():
            if tunnel.thread.is_alive():tunnel.thread.join(timeout=12)


def setup_dialog(parent, manager):
    import tkinter as tk
    import webbrowser
    dialog = tk.Frame(parent)
    dialog.pack(fill='x',padx=22,pady=12)
    tk.Label(dialog, text='ngrok 고정 주소와 인증 토큰을 한 번만 등록하세요.\n이후 관리자를 켜면 같은 주소로 자동 연결됩니다.', justify='left').pack(anchor='w', padx=20, pady=15)
    tk.Button(dialog, text='ngrok 고정 주소 확인', command=lambda: webbrowser.open('https://dashboard.ngrok.com/domains')).pack(anchor='w', padx=20)
    tk.Label(dialog, text='고정 HTTPS 주소').pack(anchor='w', padx=20, pady=(10, 0))
    current = manager.cfg.get('remote_control', {}).get('public_url', '')
    url = tk.StringVar(value=current if '.trycloudflare.com' not in current else '')
    tk.Entry(dialog, textvariable=url, width=85).pack(padx=20)
    tk.Button(dialog, text='ngrok 인증 토큰 확인', command=lambda: webbrowser.open('https://dashboard.ngrok.com/get-started/your-authtoken')).pack(anchor='w', padx=20, pady=(10, 0))
    token = tk.StringVar()
    tk.Entry(dialog, textvariable=token, show='●', width=85).pack(padx=20)
    notice = tk.StringVar(value='기존 휴대폰 연결 정보는 유지됩니다.')
    tk.Label(dialog, textvariable=notice, wraplength=660, justify='left').pack(padx=20, pady=10)
    def save():
        try:
            address = fixed_url(url.get())
            keyring = vault()
            if token.get().strip(): keyring.set_password(SERVICE, 'ngrok_authtoken', token.get().strip())
            if not keyring.get_password(SERVICE, 'ngrok_authtoken'):
                raise ValueError('ngrok 인증 토큰을 입력해 주세요.')
            with manager.report_lock:
                path = Path(manager.cfg['_config_path'])
                raw = json.loads(path.read_text(encoding='utf-8'))
                raw['remote_control'].update(public_url=address, tunnel_provider='ngrok')
                tmp = path.with_suffix('.json.tmp')
                tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding='utf-8'); tmp.replace(path)
                manager.cfg['remote_control'].update(public_url=address, tunnel_provider='ngrok')
            token.set('')
            secret = keyring.get_password(SERVICE, 'remote_skill_secret')
            dialog.clipboard_clear(); dialog.clipboard_append(address + '/kakao/skill/' + secret)
            notice.set('저장했습니다. 복사된 URL을 카카오 스킬의 URL과 Test URL에 한 번만 붙여넣고 저장하세요. 관리자가 자동 연결합니다.')
        except Exception as exc:
            notice.set(str(exc) if isinstance(exc, ValueError) else '설정 저장에 실패했습니다.')
    tk.Button(dialog, text='저장 · 카카오 스킬 URL 복사', command=save).pack()
    def copy_slot(slot):
        # 2026-11-18: both ngrok accounts stay online; Kakao uses the one pasted here.
        try:
            remote = manager.cfg.get('remote_control', {})
            address = fixed_url(remote.get('backup_public_url' if slot == 'backup' else 'public_url', ''))
            secret = vault().get_password(SERVICE, 'remote_skill_secret')
            dialog.clipboard_clear(); dialog.clipboard_append(address + '/kakao/skill/' + secret)
            notice.set(('백업' if slot == 'backup' else '기본') + ' 주소 스킬 URL을 복사했습니다. 카카오 스킬의 URL과 Test URL에 붙여넣고 저장·배포하세요.')
        except Exception as exc:
            notice.set(str(exc) if isinstance(exc, ValueError) else '주소를 복사하지 못했습니다.')
    tk.Button(dialog, text='기본 주소 스킬 URL 복사', command=lambda: copy_slot('primary')).pack(pady=(6, 0))
    tk.Button(dialog, text='백업 주소 스킬 URL 복사', command=lambda: copy_slot('backup')).pack(pady=(6, 0))
