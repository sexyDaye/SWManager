"""2026-12-15 (design 03/41): the renderer's first connect during Trial battle animation.

One ADB frame against one later renderer frame always differed while the battle moved, the fast renderer
was dropped for 60 s and ADB-captured input frames expired (windows_frame_expired, 10-50 s stalls).
A renderer frame must still equal an ADB frame of the same VM before it is used.
"""
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from rta_local import renderer as R
from test_renderer_binding_20261111 import FakeApi


def frame(seed, size=(320, 240)):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8))


class FirstConnectTests(unittest.TestCase):
    def setUp(self):
        R._OWNERS.clear();self.addCleanup(R._OWNERS.clear)
        self.r = R.MuMuRenderer(Path('C:/MuMu'), Path('C:/MuMu/x.dll'), 4)
        self.r.api = FakeApi()
        def opened():
            self.r.handle = 5;R._OWNERS[5] = self.r
        mock.patch.object(self.r, '_open', side_effect=opened).start()
        self.addCleanup(mock.patch.stopall)

    def read(self, adb, mine):
        reads = iter([(f, 0, 0) for f in adb])
        with mock.patch.object(self.r, '_capture', side_effect=list(mine)):
            return self.r.read(lambda: next(reads))

    def test_moving_screen_without_any_match_retries_in_seconds_not_a_minute(self):
        result = self.read([frame(1), frame(2)], [frame(3), frame(4)])
        self.assertIsNotNone(result)                 # the ADB frame is used this time
        self.assertEqual(self.r.handle, 0)
        self.assertLessEqual(self.r.retry_at - time.monotonic(), R.UNPROVEN_RETRY_SECONDS + .5)

    def test_renderer_matching_the_later_adb_frame_is_used(self):
        later = frame(2)
        result = self.read([frame(1), later], [frame(3), later])
        self.assertIs(result[0], later)
        self.assertEqual(self.r.handle, 5)
        self.assertGreater(self.r.verify_at, time.monotonic() + R.REVERIFY_SECONDS - 5)

    def test_renderer_frame_between_two_adb_frames_matching_the_second_is_used(self):
        later = frame(2)
        self.read([frame(1), later], [later, frame(7)])
        self.assertEqual(self.r.handle, 5)

    def test_a_static_foreign_screen_is_still_refused_for_a_minute(self):
        own = frame(1)
        result = self.read([own, own], [frame(9), frame(9)])
        self.assertIs(result[0], own)
        self.assertEqual(self.r.handle, 0)
        self.assertGreater(self.r.retry_at - time.monotonic(), 50)

    def test_first_match_needs_a_single_adb_read(self):
        own = frame(1)
        result = self.read([own], [own])
        self.assertIs(result[0], own)
        self.assertEqual(self.r.handle, 5)


if __name__ == '__main__':unittest.main()
