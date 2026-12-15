"""Explicit instance-bound MuMu startup. No desktop input or game touches."""
import json,re,subprocess,threading,time
from pathlib import Path

class LaunchError(ValueError):pass

class MuMuLauncher:
    def __init__(self,cfg,settings,*,run=subprocess.run,sleep=time.sleep):
        self.cfg=cfg;self.settings=settings;self.run=run;self.sleep=sleep
        self.cli=Path(settings['mumu_cli']);self.adb=Path(cfg['adb_executable'])
        self.launch_lock=threading.Lock();self.last_launch=float('-inf')
        self.main_started=False

    def command(self,args,timeout=20,allowed_codes=(0,)):
        result=self.run([str(x) for x in args],capture_output=True,timeout=timeout,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode not in allowed_codes:raise LaunchError('실행 도구 응답 오류')
        return result.stdout.decode('utf-8-sig',errors='replace').strip()

    def binding(self,account):
        # 2026-12-10: Android 15 players live in MuMuPlayerGlobal-15.0-N (the game's AppGuard crashes on the 12.0 engine
        # since the Windows 26H2 update); both engines are supported.
        path=Path(account['vm_config']);m=re.fullmatch(r'MuMuPlayerGlobal-(12|15)\.0-(\d+)',path.parent.parent.name)
        if not m:raise LaunchError('지원하지 않는 MuMu 인스턴스 경로')
        port=int(json.loads(path.read_text(encoding='utf8'))['vm']['nat']['port_forward']['adb']['host_port'])
        if account['serial']!=f'127.0.0.1:{port}':raise LaunchError('계정과 MuMu ADB 주소 불일치')
        return m[2]

    def engine(self,account):
        """Android engine major version of the bound player ('12' or '15')."""
        self.binding(account)
        return re.fullmatch(r'MuMuPlayerGlobal-(12|15)\.0-(\d+)',Path(account['vm_config']).parent.parent.name)[1]

    def adb_command(self,account,args,timeout=15,allowed_codes=(0,)):
        self.binding(account)
        return self.command([self.adb,'-s',account['serial'],*args],timeout,allowed_codes)

    # 2026-12-13 13:0x 다에 (user "하나가 자꾸 안켜지네 확인해서 조치해줘"): MuMu instance 4 kept 'start_finished' while its
    # process was not responding (12,487 s CPU in 50 min) and ADB stayed 'offline'; both startups (11:41, 12:18) failed
    # and nothing restarted that one instance. Android not ready this long while MuMu calls it started -> restart it.
    VM_STALL_SECONDS=90          # instance already running when the wait began
    VM_BOOT_STALL_SECONDS=150    # instance launched by this wait (before the 180 s Android timeout)

    @staticmethod
    def parse_info(text,index):
        # 2026-12-16 08:2x 칸다소바: 'info --vmindex 3' prints the instance itself ({"index": "3", "pid": ...}), not
        # {"3": {...}}. Read as {} it looked stopped, so restart_vm never ended the hung player and launch was a no-op.
        raw=json.loads(text)
        if not isinstance(raw,dict):return {}
        if str(raw.get('index'))==str(index):return raw
        inner=raw.get(str(index))
        return inner if isinstance(inner,dict) else {}

    def vm_info(self,account):
        index=self.binding(account)
        return self.parse_info(self.command([self.cli,'info','--vmindex',index]),index)

    def adb_ready(self,account):
        """True when this serial is an ADB 'device' with Android booted. Drops only this serial's transport when not."""
        state=None
        try:
            self.command([self.adb,'connect',account['serial']],5,allowed_codes=(0,1))
            state=self.adb_command(account,['get-state'],5,allowed_codes=(0,1))
            if state=='device' and self.adb_command(account,['shell','getprop','sys.boot_completed'],5)=='1':return True
        except (LaunchError,subprocess.TimeoutExpired,OSError):pass
        if state!='device':
            try:self.command([self.adb,'disconnect',account['serial']],5,allowed_codes=(0,1))
            except (LaunchError,subprocess.TimeoutExpired,OSError):pass
        return False

    def restart_vm(self,account,stop):
        """Shut down and relaunch only this account's MuMu instance. A hung instance ignores 'shutdown'; then its own
        player process (the pid MuMu reports, checked to be a MuMu player) is ended. Other instances are not touched."""
        index=self.binding(account);version=self.engine(account)
        info=self.vm_info(account);pid=info.get('pid')
        try:self.command([self.cli,'control','--vmindex',index,'--version',version,'shutdown'],60,allowed_codes=(0,1))
        except (LaunchError,subprocess.TimeoutExpired,OSError):pass
        down=False
        for _ in range(10):
            if stop.wait(2):raise LaunchError('관리자 종료')
            try:down=not self.vm_info(account).get('is_process_started')
            except (LaunchError,subprocess.TimeoutExpired,OSError,ValueError):down=False
            if down:break
        if not down and isinstance(pid,int) and pid>0:
            listed=self.command(['tasklist','/FI','PID eq %d'%pid,'/FO','CSV','/NH'],15,allowed_codes=(0,1))
            if 'MuMu' not in listed:raise LaunchError('멈춘 단말 프로세스 확인 실패')
            self.command(['taskkill','/PID',str(pid),'/F'],20,allowed_codes=(0,1,128))
            for _ in range(10):
                if stop.wait(2):raise LaunchError('관리자 종료')
                if not self.vm_info(account).get('is_process_started'):break
        with self.launch_lock:
            self.command([self.cli,'control','--vmindex',index,'--version',version,'launch'],60)
            self.last_launch=time.monotonic()

    def prepare_android(self,account,allowed,progress,stop):
        index=self.binding(account)
        if not self.cli.is_file() or not self.adb.is_file():raise LaunchError('MuMu 실행 파일 확인 필요')
        if not allowed():raise LaunchError('정지 또는 거래 확인으로 시작 차단')
        info=self.parse_info(self.command([self.cli,'info','--vmindex',index]),index)
        launched=False
        if not info.get('is_process_started'):
            launched=True
            with self.launch_lock:
                gap=float(self.settings.get('vm_launch_spacing_seconds',10))-(time.monotonic()-self.last_launch)
                if gap>0 and stop.wait(gap):raise LaunchError('관리자 종료')
                if not allowed():raise LaunchError('정지 또는 거래 확인으로 시작 차단')
                progress('vm_starting','단말 전원 켜는 중')
                if not self.main_started:
                    self.command([self.cli,'main','launch'],30);self.main_started=True
                self.command([self.cli,'control','--vmindex',index,'--version',self.engine(account),'launch'],60)
                self.last_launch=time.monotonic()
        progress('android_wait','Android 부팅 확인 중')
        started=time.monotonic();restarted=False
        deadline=started+self.settings.get('android_ready_timeout_seconds',180)
        # One MuMu-provided server, never kill-server across other accounts.
        self.command([self.adb,'start-server'],20)
        while time.monotonic()<deadline:
            if not allowed():raise LaunchError('정지 또는 거래 확인으로 시작 차단')
            # 2026-12-10 08:31 account1: the serial stayed 'offline' after MuMu had booted; 'adb connect' answers
            # 'already connected' and never refreshes it. adb_ready drops only this serial's transport (never
            # kill-server: other accounts share it); the next connect is fresh.
            if self.adb_ready(account):return
            stall=self.VM_BOOT_STALL_SECONDS if launched else self.VM_STALL_SECONDS
            if not restarted and time.monotonic()-started>=stall:
                restarted=True
                progress('vm_starting','단말 응답 없음 · 그 단말만 다시 켜는 중')
                self.restart_vm(account,stop)
                started=time.monotonic();launched=True
                deadline=started+self.settings.get('android_ready_timeout_seconds',180)
                continue
            if stop.wait(2):raise LaunchError('관리자 종료')
        raise LaunchError('Android 부팅 제한시간 초과')

    def resolve_game(self,account):
        configured=(self.settings.get('packages') or {}).get(account['id'])
        packages=self.adb_command(account,['shell','pm','list','packages','com.com2us.smon'])
        found=[s.removeprefix('package:').strip() for s in packages.splitlines() if s.startswith('package:')]
        if configured:
            if configured not in found:raise LaunchError('설정한 서머너즈워 설치 확인 필요')
            package=configured
        elif len(found)==1:package=found[0]
        else:raise LaunchError('서머너즈워 설치 패키지 식별 필요')
        if not re.fullmatch(r'com\.com2us\.smon\.[A-Za-z0-9_.]+',package):raise LaunchError('게임 패키지 확인 필요')
        activity=self.adb_command(account,['shell','cmd','package','resolve-activity','--brief',
                    '-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER',package])
        component=next((s.strip() for s in reversed(activity.splitlines()) if s.strip().startswith(package+'/')),None)
        if not component or not re.fullmatch(r'[A-Za-z0-9_.$/]+',component):raise LaunchError('게임 실행 화면 식별 필요')
        return package,component

    def open_game(self,account,allowed,progress):
        package,component=self.resolve_game(account)
        # Running games are never force-stopped, even when backgrounded.
        if self.adb_command(account,['shell','pidof',package],allowed_codes=(0,1)):
            activities=self.adb_command(account,['shell','dumpsys','activity','activities'])
            if any(package in line and ('mResumedActivity' in line or 'topResumedActivity' in line) for line in activities.splitlines()):
                progress('game_wait','이미 실행 중인 게임 확인 중');self.last_open_launched=False;return package
        if not allowed():raise LaunchError('정지 또는 거래 확인으로 시작 차단')
        progress('game_starting','서머너즈워 실행 중')
        output=self.adb_command(account,['shell','am','start','-W','-n',component],45)
        if 'Error:' in output or 'Exception' in output:raise LaunchError('서머너즈워 실행 결과 확인 필요')
        progress('game_wait','게임 접속 화면 확인 중')
        self.last_open_launched=True
        return package
