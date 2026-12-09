import io
import struct
import threading
import time
import unittest
from unittest.mock import Mock,patch
from PIL import Image
from rta_local.device import DeviceError, MuMuDevice


class PrefetchedCaptureTests(unittest.TestCase):
    def setUp(self):
        self.stop=threading.Event()
        self.device=MuMuDevice('adb.exe','unused.json','127.0.0.1:16384',self.stop)
        self.frames=[Image.new('RGB',(8,8),(value,0,0)) for value in (1,2,3)]
        self.device._read_frame=Mock(side_effect=self.read_frame)
        self.device.check_binding=Mock()
        self.device.command=Mock(return_value=b'')

    def read_frame(self):
        index=self.device._read_frame.call_count-1
        now=time.monotonic()
        time.sleep(.02)  # The fake transport must advance the Windows monotonic clock.
        return self.frames[index],now,time.monotonic()

    def test_prefetched_frame_is_newer_and_consumed_once(self):
        self.assertIs(self.device.capture(),self.frames[0])
        previous=self.device.last_capture_at
        self.device.prime_capture()
        self.device.prime_capture()
        self.assertIs(self.device.capture(),self.frames[1])
        self.assertGreater(self.device.last_capture_at,previous)
        self.assertIs(self.device.capture(),self.frames[2])
        self.assertEqual(self.device._read_frame.call_count,3)
        self.assertEqual(self.device.metrics['prefetched_captures'],1)

    def test_touch_retires_a_frame_captured_before_it(self):
        self.device.capture()
        self.device.prime_capture()
        self.device._prefetched.result(timeout=1)
        self.device.tap((1,1))
        self.assertIs(self.device.capture(),self.frames[2])
        self.assertEqual(self.device.metrics['inputs'],1)
        self.assertNotIn('prefetched_captures',self.device.metrics)

    def test_failed_prefetch_falls_back_to_a_new_read(self):
        def read():
            if self.device._read_frame.call_count==2:
                raise DeviceError('failed capture')
            return self.read_frame()
        self.device._read_frame.side_effect=read
        self.device.capture()
        self.device.prime_capture()
        self.assertIs(self.device.capture(),self.frames[2])

    def test_stop_prevents_consuming_a_queued_frame_or_touch(self):
        self.device.capture()
        self.device.prime_capture()
        self.device._prefetched.result(timeout=1)
        self.stop.set()
        with self.assertRaises(DeviceError):self.device.capture()
        with self.assertRaises(DeviceError):self.device.tap((1,1))
        self.device.command.assert_not_called()


    def test_prefetch_older_than_a_fresh_read_is_replaced(self):
        """2026-11-26 stale_frame: with cheap (renderer) reads, a frame primed one loop earlier is
        older than a new read would be; drop it and read again (design 03)."""
        self.device.capture()
        self.device.prime_capture()
        self.device._prefetched.result(timeout=1)
        time.sleep(.2)                      # the account loop worked ~0.2 s before asking again
        self.assertIs(self.device.capture(),self.frames[2])
        self.assertEqual(self.device.metrics['stale_prefetch_dropped'],1)
        self.assertLess(time.monotonic()-self.device.last_capture_at,.1)

    def test_slow_adb_reads_keep_the_prefetched_frame(self):
        self.device.capture()
        self.device.read_ema=.5             # ADB screencap: a fresh read would be as old
        self.device.prime_capture()
        self.device._prefetched.result(timeout=1)
        time.sleep(.2)
        self.device.read_ema=.5
        self.assertIs(self.device.capture(),self.frames[1])


class LocalAdbCaptureTests(unittest.TestCase):
    def setUp(self):
        self.raw=struct.pack('<IIII',320,240,1,1)+bytes(320*240*4)
        self.device=MuMuDevice('adb.exe','unused.json','127.0.0.1:16384',
                               threading.Event(),fast_capture=True)
        self.device._fast_capture=True
        self.device.check_binding=Mock()

    def test_socket_selects_bound_serial_before_capture_and_preserves_raw_pixels(self):
        reader=io.BytesIO(b'OKAYOKAY'+self.raw)
        stream=Mock()
        stream.read=reader.read
        conn=Mock()
        conn.__enter__=Mock(return_value=conn);conn.__exit__=Mock()
        ctx=Mock()
        ctx.__enter__=Mock(return_value=stream);ctx.__exit__=Mock()
        conn.makefile.return_value=ctx
        with patch('rta_local.device.socket.create_connection',return_value=conn) as connect:
            self.assertEqual(self.device.capture().size,(320,240))
        connect.assert_called_once_with(('127.0.0.1',5037),timeout=self.device.timeout)
        commands=[call.args[0][4:] for call in stream.write.call_args_list]
        self.assertEqual(commands,[b'host:transport:127.0.0.1:16384',b'exec:screencap'])

    def test_bad_socket_frame_falls_back_without_sending_input(self):
        self.device._capture_raw_socket=Mock(return_value=b'truncated')
        self.device.command=Mock(return_value=self.raw)
        self.device.capture()
        self.device.capture()
        self.device._capture_raw_socket.assert_called_once()
        self.assertEqual([call.args[0] for call in self.device.command.call_args_list],
                         [['exec-out','screencap'],['exec-out','screencap']])


if __name__=='__main__':unittest.main()
