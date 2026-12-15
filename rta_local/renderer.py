"""Read the installed MuMu renderer for one explicitly bound virtual device."""
import ctypes
import logging
import re
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

LOG = logging.getLogger(__name__)
_INT = ctypes.c_int
# The MuMu IPC DLL is not thread-safe. On 2026-11-11 three accounts connected
# in the same millisecond and every nemu_connect returned the same handle, so
# account3 read account2's screen and tapped its own game blind. Every DLL
# call is serialized and a handle another VM already owns is refused.
_DLL_LOCK = threading.RLock()
_OWNERS = {}
REVERIFY_SECONDS = 120
RECHECK_SECONDS = 15
UNPROVEN_RETRY_SECONDS = 5   # 2026-12-15: first connect during animation (no match, no mismatch proof)


class RendererUnproven(OSError):
    """No renderer frame matched ADB while the ADB screen itself was moving."""


class MuMuRenderer:
    @classmethod
    def for_device(cls, adb_executable, vm_config):
        # Match the configured VM to the same installation that supplies ADB.
        if len(vm_config.parents) < 4 or vm_config.parent.name != 'configs':
            return None
        root = vm_config.parents[3]
        match = re.fullmatch(r'MuMuPlayer(?:Global)?-\d+\.\d+-(\d+)', vm_config.parents[1].name)
        if not match or vm_config.parents[2].name != 'vms' or not Path(adb_executable).resolve().is_relative_to(root):
            return None
        dll = root / 'nx_main/sdk/external_renderer_ipc.dll'
        if not dll.is_file():
            return None
        return cls(root, dll, int(match[1]))

    def __init__(self, root, dll, index):
        self.root = root
        self.dll = dll
        self.index = index
        # RLock (2026-11-26 design 29 B): the async re-check now captures under this lock too; the sync re-check path
        # already holds it.
        self.lock = threading.RLock()
        self.handle = 0
        self.api = None
        self.buffer = None
        self.size = None
        self.retry_at = 0
        self.verify_at = 0
        # 2026-11-12 RTA: the periodic ADB identity check took 1-2 ADB reads
        # (~0.3 s each) inside capture and returned ADB's older frame; during
        # battle animation it repeated every 15 s and frames arrived 0.78-0.81 s
        # old (limit 0.75): rejected inputs and 'stale_frame' stalls (account2).
        # The check now runs beside capture; a mismatch still drops the renderer.
        self.async_reverify = True
        self.verifying = False

    def _open(self):
        with _DLL_LOCK:
            self.api = ctypes.CDLL(str(self.dll))
            self.api.nemu_connect.argtypes = [ctypes.c_wchar_p, _INT]
            self.api.nemu_connect.restype = _INT
            self.api.nemu_disconnect.argtypes = [_INT]
            self.api.nemu_disconnect.restype = None
            self.api.nemu_capture_display.argtypes = [
                _INT, _INT, _INT, ctypes.POINTER(_INT), ctypes.POINTER(_INT), ctypes.c_void_p,
            ]
            self.api.nemu_capture_display.restype = _INT
            handle = self.api.nemu_connect(str(self.root), self.index)
            if handle <= 0:
                raise OSError('MuMu renderer connection failed')
            owner = _OWNERS.get(handle)
            if owner is not None and owner is not self:
                # Never disconnect it: the handle belongs to the other VM.
                LOG.warning('MuMu VM %d renderer handle %d already belongs to VM %d', self.index, handle, owner.index)
                raise OSError('MuMu renderer handle shared')
            self.handle = handle
            _OWNERS[handle] = self
            width, height = _INT(), _INT()
            code = self.api.nemu_capture_display(handle, 0, 0, ctypes.byref(width), ctypes.byref(height), None)
            if code or not 320 <= width.value <= 8192 or not 240 <= height.value <= min(width.value, 8192):
                raise OSError('MuMu renderer display dimensions unavailable')
            self.size = width.value, height.value
            self.buffer = (ctypes.c_ubyte * (width.value * height.value * 4))()

    def _capture(self):
        with _DLL_LOCK:
            if _OWNERS.get(self.handle) is not self:
                raise OSError('MuMu renderer handle not owned')
            width, height = map(_INT, self.size)
            code = self.api.nemu_capture_display(self.handle, 0, ctypes.sizeof(self.buffer),
                                                 ctypes.byref(width), ctypes.byref(height), self.buffer)
            if code or (width.value, height.value) != self.size:
                raise OSError('MuMu renderer display changed')
        # Converting allocates an independent RGB frame before the buffer is reused. 2026-11-26 design 29 B:
        # this runs outside the shared DLL lock (the buffer is per renderer and its own lock is held by the
        # caller), so three accounts and the banner watchers do not queue behind each other's conversion.
        return Image.frombuffer('RGBA', self.size, self.buffer, 'raw', 'RGBA', 0, -1).convert('RGB')

    def try_capture(self):
        """Design 29 B (banner watcher): a renderer frame only if the renderer is verified, not due for its
        ADB re-check and not in use; never an ADB read. None otherwise."""
        if not self.handle or time.monotonic() >= self.verify_at or not self.lock.acquire(blocking=False):
            return None
        try:
            return self._capture()
        except (AttributeError, OSError, ValueError):
            return None
        finally:
            self.lock.release()

    @staticmethod
    def matches_reference(frame, reference):
        if frame.size != reference.size:
            return False
        def thumbnail(image):
            return np.asarray(image.resize((100, 56), Image.Resampling.BOX), dtype=np.int16)
        local, adb = thumbnail(frame), thumbnail(reference)
        return local.std() > 8 and adb.std() > 8 and float(np.abs(local-adb).mean()) <= 9

    def read(self, reference):
        """Recheck ADB on each native connection. Never substitute another VM."""
        # 2026-11-26 design 29 B: wait up to 50 ms for another reader (prefetch / banner watcher) instead of
        # falling back to a ~0.37 s ADB read, which made frames stale.
        if time.monotonic() < self.retry_at or not self.lock.acquire(timeout=.05):
            return None
        baseline = None
        try:
            if self.handle and time.monotonic() < self.verify_at:
                started = time.monotonic()
                frame = self._capture()
                return frame, started, time.monotonic()
            if self.handle:
                if not self.async_reverify:
                    return self._reverify(reference)
                self._start_reverify(reference)
                started = time.monotonic()
                frame = self._capture()
                return frame, started, time.monotonic()
            baseline = reference()
            self._open()
            mine = self._capture()
            if not self.matches_reference(mine, baseline[0]):
                # 2026-12-15 (design 03/41, user "시탑 … 반응속도 느리고 특정계정은 멈춰있는데"): the first
                # connect compared ONE ADB frame (~0.4 s read) with the renderer frame taken after it; during
                # Trial battle animation they always differed, the renderer was dropped for 60 s and every
                # ADB-captured input frame outlived the 2 s limit (windows_frame_expired, 10-50 s stalls).
                # The renderer frame must still equal an ADB frame of this VM: the one before it, the one
                # right after it, or a second renderer frame against that later ADB frame.
                second = reference()
                later = self._capture()
                if not (self.matches_reference(mine, second[0]) or self.matches_reference(later, second[0])):
                    if not self.matches_reference(baseline[0], second[0]):
                        raise RendererUnproven('MuMu renderer unverified while the screen moves')
                    raise OSError('MuMu renderer/ADB frame mismatch')
                baseline = second
            self.verify_at = time.monotonic() + REVERIFY_SECONDS
            LOG.info('MuMu VM %d renderer capture verified against ADB (handle %d)', self.index, self.handle)
            return baseline
        except (AttributeError, OSError, ValueError) as error:
            self._close()
            # A moving screen proves nothing either way: try again soon instead of a minute of ADB frames.
            self.retry_at = time.monotonic() + (UNPROVEN_RETRY_SECONDS if isinstance(error, RendererUnproven) else 60)
            LOG.info('MuMu VM %d using ADB capture (%s: %s)', self.index, type(error).__name__, error)
            return baseline
        finally:
            self.lock.release()

    def _start_reverify(self, reference):
        if self.verifying:
            return
        self.verifying = True
        self.verify_at = time.monotonic() + RECHECK_SECONDS   # no back-to-back starts

        def run():
            try:
                self._reverify(reference)
            except (AttributeError, OSError, ValueError) as error:
                with self.lock:
                    self._close()
                    self.retry_at = time.monotonic() + 60
                LOG.info('MuMu VM %d using ADB capture (%s: %s)', self.index, type(error).__name__, error)
            except Exception as error:   # a failed ADB read is not an identity mismatch
                LOG.info('MuMu VM %d renderer recheck skipped (%s)', self.index, type(error).__name__)
            finally:
                self.verifying = False

        threading.Thread(target=run, name=f'MuMu VM {self.index} recheck', daemon=True).start()

    def _reverify(self, reference):
        """Periodic identity check; the returned frame is always ADB's own."""
        first = reference()
        with self.lock:   # the RGB conversion is outside _DLL_LOCK now; the buffer must not be shared mid-read
            mine = self._capture()
        if self.matches_reference(mine, first[0]):
            self.verify_at = time.monotonic() + REVERIFY_SECONDS
            return first
        second = reference()
        # Battle animation also differs between two reads. Only a static ADB
        # screen that the renderer still does not show proves a foreign VM.
        with self.lock:
            mine = self._capture()
        if self.matches_reference(first[0], second[0]) and not self.matches_reference(mine, second[0]):
            LOG.warning('MuMu VM %d renderer shows a different screen than ADB; using ADB', self.index)
            raise OSError('MuMu renderer/ADB frame mismatch')
        self.verify_at = time.monotonic() + RECHECK_SECONDS
        return second

    def _close(self):
        with _DLL_LOCK:
            if self.handle and _OWNERS.get(self.handle) is self:
                _OWNERS.pop(self.handle, None)
                self.api.nemu_disconnect(self.handle)
            self.handle = 0
            self.size = self.buffer = None

    def invalidate(self):
        with self.lock:
            self._close()
