"""2026-11-26 14:30 (peer: the 14:00 KeyError stopped two accounts for 3 h; "판독 수정은 프레임 수백 장짜리
긴 경기 재생 시험으로 확인"): thousands of frames of random green blobs + 4 real bars through the enemy bar
filter and the ally bar memory must never raise, keep memory bounded and keep the 4 real enemy bars."""
import random
import unittest

import numpy as np
from PIL import Image

from rta_local.status_effects import DebuffReader
from swmanager.world_arena_adapter import WorldScreenAdapter

REAL = [(277, 80, 84, 10), (445, 96, 83, 10), (601, 90, 84, 10), (759, 97, 84, 9)]


class LongMatch(unittest.TestCase):
    def test_five_thousand_frames_of_noise(self):
        rnd = random.Random(7)
        r = DebuffReader()
        for match in range(5):
            for frame in range(1000):
                bars = [(x, y + rnd.randint(-3, 3), w, h) for x, y, w, h in REAL]
                bars += [(rnd.randint(0, 950), rnd.randint(35, 249), rnd.randint(3, 105), rnd.randint(3, 12))
                         for _ in range(rnd.randint(0, 25))]
                out = r._stable_bars(bars, ('m%d' % match, frame // 30))
                self.assertLessEqual(len(r._bar_memo[1]), 24)
                self.assertLessEqual(len(r._narrow_seen), 201)
            slots = sorted((k['x'] for k in r._bar_memo[1] if k.get('hits', 0) >= 3))
            self.assertEqual(slots, [277, 445, 601, 759])
            band = {b[0] for b in out if b[1] < 200}
            self.assertEqual(band, {277, 445, 601, 759})

    def test_ally_memory_on_long_noise(self):
        rnd = np.random.default_rng(3)
        memo = []
        for _ in range(300):
            img = rnd.integers(0, 255, (562, 1000, 3), dtype=np.uint8)
            WorldScreenAdapter.health(Image.fromarray(img), memo)
            self.assertLessEqual(len(memo), 8)


if __name__ == '__main__':
    unittest.main()
