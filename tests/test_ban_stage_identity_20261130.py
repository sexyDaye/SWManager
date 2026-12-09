"""2026-11-30 17:55 (다에 d2803d78): slot 3 read 테츠야 (31112) on every pick frame and 레골라스 (34712) at the ban
stage; the ban-stage read now decides a slot when it is a different monster. Element variants keep the first read."""
import unittest

from swmanager.world_arena_adapter import WorldScreenAdapter


class BanStageIdentity(unittest.TestCase):
    def setUp(self):
        self.a = WorldScreenAdapter.__new__(WorldScreenAdapter)
        self.a.account = 'account1'
        self.a.roster_match = 'm'

    def read(self, cid, stage, n=1):
        for _ in range(n):
            self.a.opponent_identities(None, [{'id': 'opponent:3', 'monster_id': cid}], None, stage=stage)
        return self.a.match_opponents['m']['opponent:3']

    def test_ban_read_of_other_monster_wins_over_pick_majority(self):
        self.assertEqual(self.read('31112', 'pick', 12), '31112')
        self.assertEqual(self.read('34712', 'ban'), '34712')
        self.assertEqual(self.read('31112', 'pick', 5), '34712')   # later pick-style reads do not undo it

    def test_element_variant_keeps_first_read(self):
        self.read('15711', 'pick', 6)                                # 프라하
        self.assertEqual(self.read('15715', 'ban', 3), '15711')     # 기아나 = same monster, other element

    def test_no_ban_read_keeps_majority(self):
        self.read('31112', 'pick', 3); self.read('34712', 'pick', 1)
        self.assertEqual(self.a.match_opponents['m']['opponent:3'], '31112')


if __name__ == '__main__':
    unittest.main()


class LayoutWithoutRosterMatch(unittest.TestCase):
    """2026-11-30 18:25 (희옥 'layout None'): opponents outside our roster (no monster_id from the base reader) still
    record the draft layout and the banned slot, so battle positions can be used."""

    def test_layout_and_banned_slot_without_ids(self):
        from swmanager.world_arena_adapter import OPP_ALTERNATE
        a = WorldScreenAdapter.__new__(WorldScreenAdapter)
        a.account = 'account3'
        a.roster_match = 'm3'
        entries = [{'id': 'opponent:%d' % i, 'index': i, 'banned': i == 2} for i in range(5)]
        a.opponent_identities(None, entries, OPP_ALTERNATE, stage='ban')
        self.assertEqual(a.match_layout['m3'], 'alternate')
        self.assertEqual(a.match_banned_slots['m3'], {'opponent:2'})


class CatalogPathBanStage(unittest.TestCase):
    """2026-11-30 18:30: the catalog-portrait store (rta_local.runner) follows the same ban-stage rule."""

    def test_ban_read_replaces_pick_fallback(self):
        from rta_local.runner import PolicyAdapter
        a = PolicyAdapter.__new__(PolicyAdapter)
        a.account = 'account3'
        a.roster_match = 'm4'
        a.remember_catalog_opponents({'opponent:1': '20015'}, 'pick')          # Karl fallback at the pick stage
        a.remember_catalog_opponents({'opponent:1': '20015'}, 'pick')
        self.assertEqual(a.match_opponents['m4']['opponent:1'], '20015')
        a.remember_catalog_opponents({'opponent:1': '28115'}, 'ban')           # 키아라 on the ban screen
        self.assertEqual(a.match_opponents['m4']['opponent:1'], '28115')
        a.remember_catalog_opponents({'opponent:1': '20015'}, 'pick')
        self.assertEqual(a.match_opponents['m4']['opponent:1'], '28115')
