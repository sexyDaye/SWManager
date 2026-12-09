"""Full-manager device adapter; keep every existing activity and convenience route."""
from contextlib import contextmanager
import os,threading,time
from pathlib import Path
from .device import MuMuDevice,DeviceError,InputUncertain
from .renderer import MuMuRenderer
from swmanager.adb import ADBConnectionError
import subprocess
from swmanager.windows_input import WindowsInputError

class KeyboardStop:
    def emergency_pressed(self):
        if os.name!='nt':return False
        import ctypes
        return bool(ctypes.windll.user32.GetAsyncKeyState(0x77)&0x8000)

class ManagerDevice(MuMuDevice):
    def __init__(self,account,cfg,emergency):
        super().__init__(cfg['adb_executable'],account['vm_config'],account['serial'],threading.Event(),
                         fast_capture=True)
        self.account=account;self.config=cfg;self.emergency=emergency
        self.transaction_lock=threading.RLock();self.desktop=KeyboardStop();self.frame=None
        self.max_frame_age=cfg.get('mumu',{}).get('frame_max_age_seconds',2)
        if not .75<=self.max_frame_age<=3:raise ValueError('Invalid MuMu frame age')
        self.connected=False
        self.renderer = (MuMuRenderer.for_device(self.executable, self.vm_config.resolve())
                         if os.name == 'nt' and cfg.get('mumu', {}).get('renderer_capture', True) else None)

    def _read_frame(self):
        if self.renderer:
            if self.stop.is_set():
                raise DeviceError('Stopped')
            self.check_binding()
            frame = self.renderer.read(super()._read_frame)
            if frame is not None:
                return frame
        return super()._read_frame()

    @contextmanager
    def transaction(self,respect_priority=True):
        # Deliberately per device. Never lease the other account's pointer/time.
        with self.transaction_lock:yield

    def check_stop(self,window=None):
        marker=Path(self.config['data_dir'])/'STOP'
        if self.desktop.emergency_pressed():
            marker.write_text('F8 emergency stop\n',encoding='utf8');self.emergency.set()
        if marker.exists():self.emergency.set()
        if self.emergency.is_set() or self.stop.is_set():raise WindowsInputError('windows_emergency_stop')

    def capture(self,for_input=True,reveal=True):
        with self.transaction():
            if for_input:self.check_stop()
            elif self.stop.is_set():raise WindowsInputError('windows_emergency_stop')
            for attempt in range(2):
                try:
                    if not self.connected:self.connect();self.connected=True
                    image=super().capture()
                    break
                except (DeviceError,subprocess.TimeoutExpired,OSError) as exc:
                    self.connected=False;self.frame=None
                    if self.renderer:self.renderer.invalidate()
                    if attempt:raise ADBConnectionError('adb_disconnected') from exc
                    if for_input:self.check_stop()
                    elif self.stop.is_set():raise WindowsInputError('windows_emergency_stop')
            self.frame={'at':self.last_capture_at,'size':image.size} if for_input else None
            return image

    def prime_capture(self):
        if self.connected and not self.emergency.is_set():
            super().prime_capture()

    def observe(self):return self.capture(for_input=False)
    def observe_passive(self):return self.capture(for_input=False)
    def park_pointer(self):return None # No Windows pointer was moved.

    def drag(self,start,end,duration_ms=180):
        # A slow swipe (>=600 ms) moves the list exactly the drag distance; the
        # default 180 ms is a fling that keeps scrolling after release.
        return self.tap(start,drag_end=end,duration_ms=duration_ms)

    def scroll(self,xy,direction):
        """One list step as a touch swipe (30% of the height), same gates as a tap.

        2026-11-09: the dimension region/stage lists called device.scroll, which
        only the old Windows mouse device had; Inferas (last region) paused.
        """
        return self.tap(xy,wheel=direction)

    def tap(self,point,*,wheel=None,drag_end=None,duration_ms=180):
        with self.transaction():
            self.check_stop()
            if self.config.get('mode')!='live':raise WindowsInputError('windows_live_required')
            frame,self.frame=self.frame,None
            if frame is None:raise WindowsInputError('windows_fresh_capture_required')
            if time.monotonic()-frame['at']>self.max_frame_age:raise WindowsInputError('windows_frame_expired')
            if wheel is None and drag_end is None:return super().tap(point)
            if type(duration_ms) is not int or not 100<=duration_ms<=2000:raise ValueError('Invalid touch gesture duration')
            x,y=map(round,point)
            if wheel is not None:
                if type(wheel) is not int or wheel not in (-1,1):raise ValueError('Invalid touch scroll')
                end=(x,max(0,min(frame['size'][1]-1,y-wheel*int(frame['size'][1]*.3))))
            else:end=tuple(map(round,drag_end))
            for px,py in [(x,y),end]:
                if not 0<=px<frame['size'][0] or not 0<=py<frame['size'][1]:raise ValueError('Touch gesture out of bounds')
            self.check_binding();self.check_stop()
            try:self.command(['shell','input','touchscreen','swipe',str(x),str(y),str(end[0]),str(end[1]),str(duration_ms)])
            except Exception as exc:raise InputUncertain('Touch gesture outcome uncertain; no retry') from exc
            finally:self.invalidate_prefetch()
            return True

def make_devices(accounts,cfg,emergency):
    import cv2
    cv2.setNumThreads(1) # Account threads own concurrency; avoid nested CPU pools.
    ids=[a['serial'] for a in accounts]
    if len(ids)!=len(set(ids)):raise ValueError('Duplicate MuMu instance binding')
    return [ManagerDevice(account,cfg,emergency) for account in accounts]
