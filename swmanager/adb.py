import io
import os
import subprocess
from pathlib import Path
from PIL import Image
import re
import json


class ADBConnectionError(RuntimeError):
    """A read failed after reconnecting the configured emulator only."""


class ADB:
    def __init__(self, executable, serial=None, timeout=12, vm_config=None):
        self.executable, self.serial, self.timeout = executable, serial, timeout
        self.vm_config = vm_config

    def refresh_serial(self):
        if self.vm_config:
            config = json.loads(Path(self.vm_config).read_text(encoding='utf-8'))
            port = int(config['vm']['nat']['port_forward']['adb']['host_port'])
            if not 1 <= port <= 65535:
                raise ValueError('Invalid MuMu ADB port')
            self.serial = f'127.0.0.1:{port}'
        return self.serial

    def command(self, *args, device=True):
        cmd = [self.executable]
        if device:
            if not self.serial:
                raise ValueError('ADB serial is required')
            cmd += ['-s', self.serial]
        result = subprocess.run(cmd + list(args), capture_output=True,
                                timeout=self.timeout, check=False,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        if result.returncode:
            # Do not log arbitrary command output or OAuth secrets.
            raise RuntimeError(f'ADB command failed ({result.returncode})')
        return result.stdout

    def reconnect(self):
        # Never guess another instance or reset the shared ADB server.
        self.refresh_serial()
        if not re.fullmatch(r'127\.0\.0\.1:\d{1,5}', self.serial or ''):
            raise ADBConnectionError('adb_disconnected')
        self.command('connect', self.serial, device=False)
        try:
            ok = self.command('get-state').strip() == b'device'
        except (RuntimeError, subprocess.TimeoutExpired, OSError):
            ok = False
        if not ok:
            # 2026-12-10: a stale 'offline' transport is not refreshed by 'adb connect'; drop this serial
            # only (never kill-server) and connect once more.
            try:
                self.command('disconnect', self.serial, device=False)
            except (RuntimeError, subprocess.TimeoutExpired, OSError):
                pass
            self.command('connect', self.serial, device=False)
            if self.command('get-state').strip() != b'device':
                raise ADBConnectionError('adb_disconnected')

    def _capture(self):
        data = self.command('exec-out', 'screencap', '-p')
        im = Image.open(io.BytesIO(data))
        im.load()
        return im.convert('RGB')

    def capture(self):
        try:
            previous = self.serial
            if self.refresh_serial() != previous:
                self.reconnect()
            return self._capture()
        except (RuntimeError, subprocess.TimeoutExpired, OSError, ValueError, KeyError):
            try:
                self.reconnect()
                return self._capture()
            except (RuntimeError, subprocess.TimeoutExpired, OSError, ValueError, KeyError) as exc:
                raise ADBConnectionError('adb_disconnected') from exc

    def tap(self, xy):
        raise ValueError('이 Windows 프로젝트에서는 ADB 터치 입력을 사용할 수 없습니다')

    def devices(self):
        return self.command('devices', '-l', device=False).decode(errors='replace')

    def diagnose(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.capture().save(directory / 'screen.png')
        return {key: self.command(*args).decode(errors='replace').strip()
                for key, args in {
                    'android': ('shell', 'getprop', 'ro.build.version.release'),
                    'model': ('shell', 'getprop', 'ro.product.model'),
                    'resolution': ('shell', 'wm', 'size'),
                    'density': ('shell', 'wm', 'density'),
                }.items()}
