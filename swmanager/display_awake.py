"""A thread-scoped display request for live desktop capture."""
import ctypes
import logging
import os
from contextlib import contextmanager

CONTINUOUS = 0x80000000
DISPLAY_REQUIRED = 0x00000002

@contextmanager
def display_awake(enabled=True, setter=None):
    if not enabled or (setter is None and os.name != 'nt'):
        yield
        return
    if setter is None:
        setter = ctypes.WinDLL('kernel32', use_last_error=True).SetThreadExecutionState
        setter.argtypes = [ctypes.c_uint32]
        setter.restype = ctypes.c_uint32
    previous = setter(CONTINUOUS | DISPLAY_REQUIRED)
    if not previous:
        raise ValueError('Windows 화면 켜짐 요청 실패 · 디스플레이 상태 확인 필요')
    logging.getLogger('swmanager').info('Desktop capture display request enabled')
    try:
        yield
    finally:
        setter(previous | CONTINUOUS)
        logging.getLogger('swmanager').info('Desktop capture display request released')
