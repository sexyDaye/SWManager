"""2026-11-26: _stable_bars narrow-bar memo overflow raised KeyError and stopped 다에/희옥 mid-match."""
import unittest

from rta_local.status_effects import DebuffReader, HP_BAR_FULL_PIXELS


class Overflow(unittest.TestCase):
    def test_many_narrow_blobs_never_raise(self):
        r = DebuffReader.__new__(DebuffReader)
        for i in range(450):                       # > 200 distinct narrow places
            bars = [(10 + (i * 7) % 900, 20 + (i * 13) % 500, int(HP_BAR_FULL_PIXELS * .2), 7)]
            r._stable_bars(bars, ('m1', i))
        self.assertLessEqual(len(r._narrow_seen), 201)


if __name__ == '__main__':
    unittest.main()
