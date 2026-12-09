"""Design 03 step 3 (2026-11-26): enemy status icon names are read once per own turn and bar position
(they took ~210 ms on every frame of our turn); a new turn or an expired entry reads again."""
import unittest
from unittest import mock

from rta_local.status_effects import DebuffReader


class CellCache(unittest.TestCase):
    def setUp(self):
        self.r = DebuffReader()
        self.r.icons = mock.Mock()
        self.r.icons.cells.return_value = [('stun', 'debuffs', 100, 50)]
        self.r.icons.turns.return_value = 2

    def test_same_turn_same_bar_reads_once(self):
        a = self.r._cells(None, (90, 80, 60, 6), ('m', 3))
        b = self.r._cells(None, (92, 110, 58, 6), ("m", 3))          # bobbed 30 px down
        self.assertEqual(a, b)
        self.assertEqual(self.r.icons.cells.call_count, 1)
        self.assertEqual(a[0][4], 2)

    def test_new_turn_or_other_bar_reads_again(self):
        self.r._cells(None, (90, 80, 60, 6), ('m', 3))
        self.r._cells(None, (300, 80, 60, 6), ('m', 3))
        self.r._cells(None, (90, 80, 60, 6), ('m', 4))
        self.assertEqual(self.r.icons.cells.call_count, 3)

    def test_expired_entry_and_no_key_read_again(self):
        self.r._cells(None, (90, 80, 60, 6), ('m', 3))
        with mock.patch('time.monotonic', return_value=10 ** 9):
            self.r._cells(None, (90, 80, 60, 6), ('m', 3))
        self.r._cells(None, (90, 80, 60, 6), None)
        self.assertEqual(self.r.icons.cells.call_count, 3)



class BarFragments(unittest.TestCase):
    """2026-11-26 옥절 9th match (6a254dc2): green combat text over an HP bar left only pieces
    (read 14-22 %, track uid jumped 1 -> 5 -> 9). Real bars per frame (1000x562 coords) from that match."""
    FULL = [(277, 80, 84, 10), (445, 96, 83, 10), (601, 90, 84, 10), (759, 97, 84, 9)]

    def test_pieces_of_a_known_bar_are_replaced_by_its_last_clean_reading(self):
        r = DebuffReader()
        for _ in range(3):
            r._stable_bars(self.FULL, ('m', 1))
        text_over = [(315, 80, 15, 10), (331, 80, 29, 9), (601, 91, 84, 10), (760, 96, 83, 9), (445, 99, 82, 8)]
        out = r._stable_bars(text_over, ('m', 2))
        self.assertIn((277, 80, 84, 10), out)
        self.assertNotIn((331, 80, 29, 9), out)
        self.assertNotIn((315, 80, 15, 10), out)

    def test_low_hp_bar_keeps_its_left_edge_and_counts(self):
        r = DebuffReader()
        for _ in range(3):
            r._stable_bars(self.FULL, ('m', 1))
        low = [(277, 81, 6, 9)] + self.FULL[1:]
        self.assertNotIn((277, 81, 6, 9), r._stable_bars(low, ('m', 2)))   # sudden 92 %p fall: wait a frame
        self.assertIn((277, 81, 6, 9), r._stable_bars(low, ('m', 2)))      # second frame: accepted

    def test_right_covered_bar_one_frame_keeps_the_accepted_value(self):
        # 다에 d1ee5c6f: .96 -> .06 -> .85 (right part covered by text for one frame)
        r = DebuffReader()
        for _ in range(3):
            r._stable_bars(self.FULL, ('m', 1))
        out = r._stable_bars([(601, 90, 5, 10)] + [b for b in self.FULL if b[0] != 601], ('m', 1))
        self.assertIn((601, 90, 84, 10), out)
        out = r._stable_bars(self.FULL, ('m', 1))
        self.assertIn((601, 90, 84, 10), out)

    def test_bar_bobbing_vertically_is_the_same_slot(self):
        r = DebuffReader()
        r._stable_bars(self.FULL, ('m', 1))
        out = r._stable_bars([(601, 121, 84, 10)], ('m', 2))
        self.assertEqual(out, [(601, 121, 84, 10)])

    def test_first_frame_fragment_slot_folds_into_the_real_bar(self):
        r = DebuffReader()
        r._stable_bars([(289, 81, 26, 8)], ('m', 1))          # first frame: only a piece was visible
        r._stable_bars(self.FULL, ('m', 2))
        out = r._stable_bars([(331, 80, 29, 9)], ('m', 3))
        self.assertNotIn((331, 80, 29, 9), out)

    def test_ghost_blob_never_becomes_a_fifth_enemy(self):
        # dab1b57d: a fixed narrow green pattern passed '3 frames' and became an enemy at 6 %
        r = DebuffReader()
        for _ in range(3):
            r._stable_bars(self.FULL, ('m', 1))
        for _ in range(10):
            self.assertNotIn((797, 112, 17, 7), r._stable_bars(self.FULL + [(797, 112, 17, 7)], ('m', 1)))

    def test_low_bar_after_a_restart_is_learned(self):
        r = DebuffReader()                                      # no slots known (restart mid-match)
        outs = [r._stable_bars([(277, 80, 6, 9)], ('m', 1)) for _ in range(5)]
        self.assertEqual(outs[:4], [[], [], [], []])
        self.assertIn((277, 80, 6, 9), outs[4])

    def test_one_off_slot_is_not_restored(self):
        r = DebuffReader()
        r._stable_bars([(639, 78, 83, 9)], ('m', 1))          # one frame of a wide green blob
        self.assertEqual(r._stable_bars([(679, 78, 14, 9)], ('m', 1)), [])

    def test_without_a_match_scope_nothing_changes(self):
        bars = [(331, 80, 29, 9)]
        self.assertEqual(DebuffReader()._stable_bars(bars, None), bars)


if __name__ == '__main__':
    unittest.main()
