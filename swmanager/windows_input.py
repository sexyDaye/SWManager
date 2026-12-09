"""Windows desktop capture and foreground mouse input. No Android/ADB calls.

One shared transaction serializes capture -> recognition -> fresh capture -> click
across every account. Window identity and geometry are checked again before input.
"""
import ctypes
import logging
import math
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from ctypes import wintypes as W
from PIL import ImageGrab


class WindowsInputError(ValueError):
    pass


@dataclass(frozen=True)
class Window:
    handle: int
    pid: int
    title: str
    process: str
    client: tuple
    dpi: int = 96


def viewport(window, settings, minimum=(630, 354)):
    left, top, right, bottom = window.client
    insets = settings.get('client_insets', [0, 40, 0, 0])
    if (len(insets) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, float))
                             or not math.isfinite(v) or v < 0 for v in insets)):
        raise WindowsInputError('windows_invalid_viewport')
    units = settings.get('insets_units', 'physical')
    if units not in {'physical', 'logical'}:
        raise WindowsInputError('windows_invalid_viewport')
    scale = window.dpi / 96 if units == 'logical' else 1
    a, b, c, d = [round(v * scale) for v in insets]
    left, top, right, bottom = left+a, top+b, right-c, bottom-d
    ratio = settings.get('aspect_ratio', [16, 9])
    if len(ratio) != 2 or any(isinstance(v, bool) or not isinstance(v, (int, float))
                              or not math.isfinite(v) or v <= 0 for v in ratio):
        raise WindowsInputError('windows_invalid_viewport')
    width, height = right-left, bottom-top
    if width <= 0 or height <= 0:
        raise WindowsInputError('windows_invalid_viewport')
    target = ratio[0] / ratio[1]
    if abs(width-height*target) <= 1:
        # Integer-sized windows can differ by one raster pixel from 16:9.
        # Preserve this valid size instead of cropping below the minimum.
        pass
    elif width / height > target:
        fitted = round(height * target)
        left += (width-fitted)//2
        right = left+fitted
    else:
        fitted = round(width / target)
        top += (height-fitted)//2
        bottom = top+fitted
    if right-left < minimum[0] or bottom-top < minimum[1]:
        raise WindowsInputError('windows_viewport_too_small')
    return left, top, right, bottom


def visibility_points(rect):
    # Outer pixels may overlap a taskbar or window border. Positive visual
    # recognition checks the game content; tap separately checks its exact point.
    left, top, right, bottom = rect
    mx = max(16, round((right-left)*.05))
    my = max(16, round((bottom-top)*.05))
    return [(left+mx, top+my), (right-mx-1, top+my),
            (left+mx, bottom-my-1), (right-mx-1, bottom-my-1),
            ((left+right)//2, (top+bottom)//2)]

def capture_visibility_points(rect):
    """Cover the interior too: another window can miss all five old probes."""
    left,top,right,bottom=rect
    return [(left+round((right-left-1)*(col+.5)/9),top+round((bottom-top-1)*(row+.5)/7))
            for row in range(7) for col in range(9)]


def resolve_window(windows, settings):
    process = settings.get('process_name', '')
    pattern = settings.get('title_regex', '')
    if not process or not pattern:
        raise WindowsInputError('windows_binding_required')
    try:
        expression = re.compile(pattern)
    except re.error as exc:
        raise WindowsInputError('windows_binding_required') from exc
    matches = [w for w in windows if Path(w.process).name.lower() == process.lower()
               and expression.search(w.title)]
    if len(matches) != 1:
        raise WindowsInputError('windows_window_ambiguous' if matches else 'windows_window_missing')
    return matches[0]


class MouseCoordinator:
    def __init__(self):
        self.lock = threading.RLock()
        self.emergency = threading.Event()
        self.own_last_input = None
        self.accounts = []
        self.priority_owner = None
        self.priority_until = 0

    def prioritize(self,account,seconds=.3):
        # A short lease prevents ordinary accounts from taking another desktop
        # transaction while a verified timed turn is being handled. An existing
        # DOWN/UP transaction always finishes; it must never be interrupted.
        self.priority_owner=account
        self.priority_until=time.monotonic()+seconds

    def yields(self,account):
        return self.priority_owner not in (None,account) and time.monotonic()<self.priority_until


def ensure_legacy_stopped(path):
    """Read/lock check only; never writes or stops the preserved manager."""
    if not path or not Path(path).exists():
        return
    import msvcrt
    try:
        with Path(path).open('r+b') as stream:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError as exc:
        raise WindowsInputError('windows_legacy_manager_running') from exc


class WindowsDesktop:
    """Small Win32 adapter; test doubles implement the same methods."""
    def __init__(self):
        if os.name != 'nt':
            raise WindowsInputError('windows_required')
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.enum_callback = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        # Explicit signatures prevent 64-bit HWND/pointer truncation.
        definitions = {
            'EnumWindows': ([self.enum_callback, W.LPARAM], W.BOOL),
            'GetWindowTextLengthW': ([W.HWND], ctypes.c_int),
            'GetWindowTextW': ([W.HWND, W.LPWSTR, ctypes.c_int], ctypes.c_int),
            'GetWindowThreadProcessId': ([W.HWND, ctypes.POINTER(W.DWORD)], W.DWORD),
            'GetClientRect': ([W.HWND, ctypes.POINTER(W.RECT)], W.BOOL),
            'ClientToScreen': ([W.HWND, ctypes.POINTER(W.POINT)], W.BOOL),
            'IsWindowVisible': ([W.HWND], W.BOOL),
            'IsIconic': ([W.HWND], W.BOOL),
            'IsWindow': ([W.HWND], W.BOOL),
            'GetForegroundWindow': ([], W.HWND),
            'SetForegroundWindow': ([W.HWND], W.BOOL),
            'BringWindowToTop': ([W.HWND], W.BOOL),
            'AttachThreadInput': ([W.DWORD, W.DWORD, W.BOOL], W.BOOL),
            'GetAncestor': ([W.HWND, W.UINT], W.HWND),
            'WindowFromPoint': ([W.POINT], W.HWND),
            'GetAsyncKeyState': ([ctypes.c_int], ctypes.c_short),
            'GetSystemMetrics': ([ctypes.c_int], ctypes.c_int),
            'SetThreadDpiAwarenessContext': ([W.HANDLE], W.HANDLE),
            'GetDpiForWindow': ([W.HWND], W.UINT),
        }
        for name, (args, returns) in definitions.items():
            function = getattr(self.user, name)
            function.argtypes, function.restype = args, returns
        self.kernel.GetCurrentThreadId.argtypes = []
        self.kernel.GetCurrentThreadId.restype = W.DWORD
        self.kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
        self.kernel.OpenProcess.restype = W.HANDLE
        self.kernel.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
        self.kernel.QueryFullProcessImageNameW.restype = W.BOOL
        self.kernel.CloseHandle.argtypes, self.kernel.CloseHandle.restype = [W.HANDLE], W.BOOL

    @contextmanager
    def physical_pixels(self):
        previous = self.user.SetThreadDpiAwarenessContext(W.HANDLE(-4))
        if not previous:
            raise WindowsInputError('windows_dpi_unavailable')
        try:
            yield
        finally:
            self.user.SetThreadDpiAwarenessContext(previous)

    def _process(self, pid):
        handle = self.kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ''
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            length = W.DWORD(len(buffer))
            return buffer.value if self.kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length)) else ''
        finally:
            self.kernel.CloseHandle(handle)

    def window(self, hwnd):
        if not self.user.IsWindow(hwnd) or not self.user.IsWindowVisible(hwnd):
            raise WindowsInputError('windows_window_missing')
        if self.user.IsIconic(hwnd):
            raise WindowsInputError('windows_window_minimized')
        pid = W.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        buffer = ctypes.create_unicode_buffer(self.user.GetWindowTextLengthW(hwnd)+1)
        self.user.GetWindowTextW(hwnd, buffer, len(buffer))
        with self.physical_pixels():
            rect = W.RECT()
            if not self.user.GetClientRect(hwnd, ctypes.byref(rect)):
                raise WindowsInputError('windows_window_missing')
            point = W.POINT(0, 0)
            if not self.user.ClientToScreen(hwnd, ctypes.byref(point)):
                raise WindowsInputError('windows_window_missing')
            client = (point.x, point.y, point.x+rect.right, point.y+rect.bottom)
        return Window(int(hwnd), pid.value, buffer.value, self._process(pid.value), client,
                      int(self.user.GetDpiForWindow(hwnd)) or 96)

    def windows(self):
        result = []
        @self.enum_callback
        def each(hwnd, unused):
            try:
                result.append(self.window(hwnd))
            except WindowsInputError:
                pass
            return True
        if not self.user.EnumWindows(each, 0):
            raise WindowsInputError('windows_enumeration_failed')
        return result

    def foreground(self):
        hwnd = self.user.GetForegroundWindow()
        return int(self.user.GetAncestor(hwnd, 3) or hwnd or 0)

    def focus(self, hwnd, timeout):
        # Foreground identity does not prove unobscured Z-order (owned MuMu
        # renderers/overlays can remain behind another window).
        self.user.BringWindowToTop(hwnd)
        if self.foreground() != hwnd:
            self.user.SetForegroundWindow(hwnd)
            if self.foreground() != hwnd:
                # MuMu owns a separate renderer thread. Share its foreground
                # input queue briefly for activation, then always detach.
                active=self.user.GetForegroundWindow()
                foreground_thread=self.user.GetWindowThreadProcessId(active,None) if active else 0
                current_thread=self.kernel.GetCurrentThreadId()
                attached=bool(foreground_thread and foreground_thread!=current_thread and
                              self.user.AttachThreadInput(current_thread,foreground_thread,True))
                try:
                    self.user.BringWindowToTop(hwnd)
                    self.user.SetForegroundWindow(hwnd)
                finally:
                    if attached:self.user.AttachThreadInput(current_thread,foreground_thread,False)
        deadline = time.monotonic()+timeout
        while self.foreground() != hwnd and time.monotonic() < deadline:
            time.sleep(.025)
        if self.foreground() != hwnd:
            raise WindowsInputError('windows_focus_denied')
        time.sleep(.05)  # Let the renderer/Z-order settle before hit testing.

    def target_at(self, xy):
        with self.physical_pixels():
            hwnd = self.user.WindowFromPoint(W.POINT(*xy))
            # MuMu renders the game in an owned top-level window. ROOTOWNER
            # maps that renderer to the bound Android Device host window.
            return int(self.user.GetAncestor(hwnd, 3) or hwnd or 0)

    def virtual_screen(self):
        with self.physical_pixels():
            return tuple(self.user.GetSystemMetrics(i) for i in (76, 77, 78, 79))

    def grab(self, rect):
        with self.physical_pixels():
            return ImageGrab.grab(bbox=rect, all_screens=True).convert('RGB')

    def last_input(self):
        class LastInput(ctypes.Structure):
            _fields_ = [('cbSize', W.UINT), ('dwTime', W.DWORD)]
        info = LastInput(ctypes.sizeof(LastInput), 0)
        self.user.GetLastInputInfo.argtypes = [ctypes.POINTER(LastInput)]
        self.user.GetLastInputInfo.restype = W.BOOL
        if not self.user.GetLastInputInfo(ctypes.byref(info)):
            raise WindowsInputError('windows_input_state_unavailable')
        return info.dwTime

    def idle_seconds(self, last):
        self.kernel.GetTickCount.restype = W.DWORD
        return ((self.kernel.GetTickCount()-last) & 0xffffffff)/1000

    def held_buttons(self):
        return any(self.user.GetAsyncKeyState(key) & 0x8000 for key in (1, 2, 4))

    def emergency_pressed(self):
        return bool(self.user.GetAsyncKeyState(0x77) & 0x8000)  # F8

    def _send(self, flags, dx=0, dy=0, data=0):
        class Mouse(ctypes.Structure):
            _fields_ = [('dx', W.LONG), ('dy', W.LONG), ('mouseData', W.DWORD),
                        ('dwFlags', W.DWORD), ('time', W.DWORD), ('dwExtraInfo', ctypes.c_size_t)]
        class Union(ctypes.Union):
            _fields_ = [('mouse', Mouse)]
        class Input(ctypes.Structure):
            _anonymous_ = ('payload',)
            _fields_ = [('type', W.DWORD), ('payload', Union)]
        event = Input(type=0, payload=Union(mouse=Mouse(dx, dy, data & 0xffffffff, flags, 0, 0)))
        self.user.SendInput.argtypes = [W.UINT, ctypes.POINTER(Input), ctypes.c_int]
        self.user.SendInput.restype = W.UINT
        if self.user.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
            raise WindowsInputError('windows_click_uncertain')

    def move(self, xy):
        left, top, width, height = self.virtual_screen()
        if not (left <= xy[0] < left+width and top <= xy[1] < top+height):
            raise WindowsInputError('windows_viewport_offscreen')
        self._send(0x0001 | 0x8000 | 0x4000,
                   round((xy[0]-left)*65535/(width-1)), round((xy[1]-top)*65535/(height-1)))

    def down(self):
        self._send(0x0002)

    def up(self):
        self._send(0x0004)

    def wheel(self,direction):
        self._send(0x0800,data=-120*direction)


class WindowsMouse:
    def __init__(self, account, config, desktop=None, coordinator=None, emergency=None, stop=None):
        self.account, self.config = account, config
        self.desktop = desktop or WindowsDesktop()
        self.coordinator = coordinator or MouseCoordinator()
        self.emergency, self.stop = emergency, stop
        self.frame = None
        self.next_reveal = 0

    @contextmanager
    def transaction(self,respect_priority=True):
        if respect_priority and self.coordinator.yields(self.account['id']):raise WindowsInputError('windows_realtime_yield')
        with self.coordinator.lock:
            if respect_priority and self.coordinator.yields(self.account['id']):raise WindowsInputError('windows_realtime_yield')
            yield

    def check_stop(self, window=None):
        if self.desktop.emergency_pressed():
            self.coordinator.emergency.set()
        if (self.coordinator.emergency.is_set() or self.emergency and self.emergency.is_set()
                or self.stop and self.stop.is_set()):
            raise WindowsInputError('windows_emergency_stop')
        if self.config.get('mode') == 'live':
            protected = self.config.get('protected_windows', [])
            # With protected selectors configured, separate QA instances may run
            # alongside production. A protected instance is checked before focus.
            if not protected or (window is not None and any(
                    Path(window.process).name.lower() == b['process_name'].lower()
                    and re.search(b['title_regex'], window.title) for b in protected)):
                ensure_legacy_stopped(self.config.get('legacy_manager_lock'))

    def user_guard(self):
        self.check_stop()
        last = self.desktop.last_input()
        if self.desktop.held_buttons() or (not self.config.get('allow_user_activity', False) and
                last != self.coordinator.own_last_input and
                self.desktop.idle_seconds(last) < self.config.get('mouse_idle_seconds', 2)):
            now=time.monotonic()
            if now-getattr(self,'last_guard_log',0)>5:
                logging.getLogger('swmanager').info('%s input_guard held=%s idle=%.3f last=%s own=%s signed=%s',self.account['id'],self.desktop.held_buttons(),self.desktop.idle_seconds(last),last,self.coordinator.own_last_input,getattr(self.desktop,'is_own_input',lambda stamp:False)(last))
                self.last_guard_log=now
            raise WindowsInputError('windows_user_active')
        return last

    def geometry(self, window):
        rect = viewport(window, self.account['window'], self.config.get('minimum_viewport', [630, 354]))
        left, top, width, height = self.desktop.virtual_screen()
        if rect[0] < left or rect[1] < top or rect[2] > left+width or rect[3] > top+height:
            raise WindowsInputError('windows_viewport_offscreen')
        return rect

    def observe(self):
        return self.capture(for_input=False)

    def observe_passive(self):
        return self.capture(for_input=False, reveal=False)

    def capture(self, for_input=True, reveal=True):
        # Read-only visible-window capture does not move focus/cursor and need
        # not yield to a different account's input-priority lease.
        with self.transaction(respect_priority=for_input or reveal):
            self.frame = None
            before = self.user_guard() if for_input else self.desktop.last_input()
            windows = self.desktop.windows()
            window = resolve_window(windows, self.account['window'])
            if for_input:self.check_stop(window)
            for other in self.coordinator.accounts:
                if other['id'] == self.account['id']:
                    continue
                try:
                    foreign = resolve_window(windows, other['window'])
                except WindowsInputError:
                    continue
                if foreign.handle == window.handle:
                    raise WindowsInputError('windows_account_collision')
            if for_input:
                rect_before = self.geometry(window)
                if (self.config.get('mode')=='live' and
                        any(self.desktop.target_at(p)!=window.handle for p in visibility_points(rect_before))):
                    if time.monotonic()<self.next_reveal:
                        raise WindowsInputError('windows_window_obscured')
                    self.next_reveal=time.monotonic()+2
                self.desktop.focus(window.handle, self.config.get('focus_timeout_seconds', 2))
            focused = self.desktop.window(window.handle)
            if focused.pid != window.pid or focused.process != window.process:
                raise WindowsInputError('windows_window_missing')
            window = focused
            # Recheck identity after focusing; a recycled HWND cannot redirect input.
            if resolve_window([window], self.account['window']) != window:
                raise WindowsInputError('windows_window_missing')
            rect = self.geometry(window)
            points = capture_visibility_points(rect)
            revealed = False
            if (not for_input and reveal and self.config.get('mode') == 'live'
                    and any(self.desktop.target_at(p) != window.handle for p in points)):
                # Allow active observation to reach the existing foreground
                # input path. Paused recovery never takes focus.
                before = self.user_guard()
                self.check_stop(window)
                if time.monotonic()<self.next_reveal:
                    raise WindowsInputError('windows_window_obscured')
                self.next_reveal=time.monotonic()+2
                self.desktop.focus(window.handle, self.config.get('focus_timeout_seconds', 2))
                if self.desktop.window(window.handle) != window:
                    raise WindowsInputError('windows_geometry_changed')
                revealed = True
            if any(self.desktop.target_at(p) != window.handle for p in points):
                raise WindowsInputError('windows_window_obscured')
            image = self.desktop.grab(rect)
            if any(self.desktop.target_at(p)!=window.handle for p in points):
                raise WindowsInputError('windows_window_obscured')
            if image.size != (rect[2]-rect[0], rect[3]-rect[1]):
                raise WindowsInputError('windows_invalid_capture')
            if (for_input or revealed) and (self.desktop.foreground() != window.handle or
                    not self.config.get('allow_user_activity', False) and self.desktop.last_input() != before):
                raise WindowsInputError('windows_user_active')
            if self.desktop.window(window.handle) != window:
                raise WindowsInputError('windows_geometry_changed')
            if for_input:
                self.frame = (window, rect, before, time.monotonic())
            # A successful reveal must not delay the next account switch.
            # Only failed reveals retain the short retry backoff.
            if for_input or revealed:self.next_reveal=0
            return image

    def tap(self, xy, *, wheel=None, drag_end=None):
        with self.transaction():
            if wheel is not None and (type(wheel) is not int or wheel not in {-1,1}):
                raise WindowsInputError('windows_invalid_scroll')
            if self.config.get('mode') != 'live':
                raise WindowsInputError('windows_live_required')
            if self.account['window'].get('viewport_verified') is not True:
                raise WindowsInputError('windows_viewport_unverified')
            frame, self.frame = self.frame, None  # Never reuse or retry an input frame.
            if not frame:
                raise WindowsInputError('windows_fresh_capture_required')
            window, rect, last, captured = frame
            if time.monotonic()-captured > self.config.get('frame_max_age_seconds', 3):
                raise WindowsInputError('windows_frame_expired')
            self.check_stop(window)
            if self.desktop.held_buttons() or (not self.config.get('allow_user_activity', False) and self.desktop.last_input() != last):
                raise WindowsInputError('windows_user_active')
            if self.desktop.foreground() != window.handle:
                raise WindowsInputError('windows_focus_changed')
            if self.desktop.window(window.handle) != window:
                raise WindowsInputError('windows_geometry_changed')
            if len(xy) != 2 or any(isinstance(v, bool) or not isinstance(v, int) for v in xy):
                raise WindowsInputError('windows_invalid_coordinate')
            if not (0 <= xy[0] < rect[2]-rect[0] and 0 <= xy[1] < rect[3]-rect[1]):
                raise WindowsInputError('windows_invalid_coordinate')
            point = (rect[0]+xy[0], rect[1]+xy[1])
            path=[]
            if drag_end is not None:
                if wheel is not None or len(drag_end)!=2 or any(type(v) is not int for v in drag_end):
                    raise WindowsInputError('windows_invalid_coordinate')
                if not (0<=drag_end[0]<rect[2]-rect[0] and 0<=drag_end[1]<rect[3]-rect[1]):
                    raise WindowsInputError('windows_invalid_coordinate')
                path=[(rect[0]+round(xy[0]+(drag_end[0]-xy[0])*i/10),rect[1]+round(xy[1]+(drag_end[1]-xy[1])*i/10)) for i in range(1,11)]
                if any(self.desktop.target_at(p)!=window.handle for p in path):raise WindowsInputError('windows_window_obscured')
            if self.desktop.target_at(point) != window.handle:
                raise WindowsInputError('windows_window_obscured')
            self.desktop.move(point)
            self.coordinator.own_last_input = self.desktop.last_input()
            self.check_stop(window)
            if (self.desktop.foreground() != window.handle or self.desktop.target_at(point) != window.handle
                    or self.desktop.window(window.handle) != window
                    or self.desktop.held_buttons() or (not self.config.get('allow_user_activity', False) and
                    self.desktop.last_input() != self.coordinator.own_last_input)):
                raise WindowsInputError('windows_focus_changed')
            if wheel is not None:
                try:self.desktop.wheel(wheel)
                finally:self.coordinator.own_last_input=self.desktop.last_input()
                self.completed_input=(window,self.coordinator.own_last_input)
                return
            try:
                self.desktop.down()
                # MuMu samples mouse state on render frames; a zero-duration
                # click can disappear before it becomes an Android touch.
                if path:
                    self.coordinator.own_last_input=self.desktop.last_input()
                    for p in path:
                        self.check_stop(window)
                        if (self.desktop.foreground()!=window.handle or self.desktop.window(window.handle)!=window
                                or self.desktop.target_at(p)!=window.handle
                                or (not self.config.get('allow_user_activity',False) and self.desktop.last_input() != self.coordinator.own_last_input)):
                            raise WindowsInputError('windows_focus_changed')
                        self.desktop.move(p);self.coordinator.own_last_input=self.desktop.last_input();time.sleep(.04)
                else:time.sleep(.10)
            finally:
                # Release even if SendInput's result is uncertain. Never repeat DOWN.
                try:
                    self.desktop.up()
                finally:
                    self.coordinator.own_last_input = self.desktop.last_input()
            self.completed_input=(window,self.coordinator.own_last_input)

    def scroll(self,xy,direction):
        """One wheel step through the same fresh-frame/focus/F8 gates as a tap."""
        self.tap(xy,wheel=direction)

    def drag(self,start,end,duration_ms=None):  # duration only applies to MuMu touch swipes
        """Carousel gesture using the same consumed frame, focus and F8 gates."""
        self.tap(start,drag_end=end)

    def park_pointer(self):
        """Move only to verified host chrome; never reveal or click a window."""
        with self.transaction():
            completed=getattr(self,'completed_input',None)
            if not completed:return False
            window,last=completed
            self.completed_input=None
            try:
                self.check_stop(window)
                if (self.desktop.last_input()!=last or self.desktop.held_buttons()
                        or self.desktop.foreground()!=window.handle
                        or self.desktop.window(window.handle)!=window):return False
                rect=self.geometry(window)
                # A real toolbar must exist above the game viewport. Never
                # replace missing chrome with an arbitrary point in the game.
                settings=self.account['window']
                top_chrome=settings.get('client_insets',[0,40,0,0])[1]
                if settings.get('insets_units','physical')=='logical':top_chrome*=window.dpi/96
                if top_chrome<20 or rect[1]-window.client[1]<20:return False
                point=(window.client[0]+20,window.client[1]+10)
                if self.desktop.target_at(point)!=window.handle:return False
                self.desktop.move(point)
                self.coordinator.own_last_input=self.desktop.last_input()
                return True
            except WindowsInputError:
                return False  # Parking cannot turn a completed click uncertain.

    def diagnose(self, directory):
        image = self.capture()
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        image.save(directory / 'screen.png')
        window, rect, _, _ = self.frame
        return {'backend': 'windows', 'window_title': window.title, 'pid': window.pid,
                'viewport': list(rect), 'resolution': list(image.size), 'dpi': window.dpi,
                'viewport_verified': self.account['window'].get('viewport_verified', False)}


def make_devices(accounts, cfg, emergency):
    if cfg.get('input_backend') != 'windows':
        raise ValueError('Windows 프로젝트는 input_backend=windows만 지원합니다')
    coordinator = MouseCoordinator()
    coordinator.accounts = accounts
    desktop = WindowsDesktop()
    return [WindowsMouse(a, {**cfg.get('windows', {}), 'mode': cfg['mode']}, desktop,
                         coordinator, emergency) for a in accounts]
