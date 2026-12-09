"""Design 34 D1 (2026-12-03): live recognition fixes.

1. Ban decision: opponent slots this frame did not read take the match store's name (pick-stage reads).
2. Ban-screen washed opponent tiles: chroma measured after removing the shared wash (a*icon + b).
3. First own turn: empty ally columns filled from HP-bar structure (badge digits + gauge track)."""
import logging
import unittest

import numpy as np

from rta_local.portrait import DenseCatalogPortraits
from rta_local.runner import PolicyAdapter
from swmanager.world_arena_adapter import WorldScreenAdapter


class StoreFill(unittest.TestCase):
    def adapter(self, store):
        a = PolicyAdapter.__new__(PolicyAdapter)
        a.account = 'account2'
        a.roster_match = 'm'
        a.match_opponents = {'m': dict(store)}
        return a

    def entries(self, n=5):
        return [{'id': 'opponent:%d' % i} for i in range(n)]

    def test_missing_slots_take_store_names(self):
        a = self.adapter({'opponent:0': '14615', 'opponent:2': '17012', 'opponent:4': '25412',
                          'opponent:1': '34712', 'opponent:3': '23715'})
        out = a.fill_from_match_store({'opponent:1': '34712', 'opponent:3': '23715'}, self.entries())
        self.assertEqual(len(out), 5)
        self.assertEqual(out['opponent:0'], '14615')

    def test_frame_read_wins_and_no_duplicate_monster(self):
        a = self.adapter({'opponent:0': '14615', 'opponent:1': '17012'})
        out = a.fill_from_match_store({'opponent:0': '99999', 'opponent:2': '17012'}, self.entries())
        self.assertEqual(out['opponent:0'], '99999')       # this frame's read is kept
        self.assertNotIn('opponent:1', out)                # 17012 is already on slot 2 this frame

    def test_only_visible_slots_and_no_store(self):
        a = self.adapter({'opponent:4': '25412'})
        self.assertEqual(a.fill_from_match_store({}, self.entries(3)), {})     # slot 4 not on screen
        b = self.adapter({})
        self.assertEqual(b.fill_from_match_store({'opponent:0': '1'}, self.entries()), {'opponent:0': '1'})

    def test_other_match_store_not_used(self):
        a = self.adapter({'opponent:0': '14615'})
        a.roster_match = 'other'
        self.assertEqual(a.fill_from_match_store({}, self.entries()), {})

    def test_store_votes_not_fed_by_fill(self):
        a = self.adapter({'opponent:0': '14615'})
        a.fill_from_match_store({}, self.entries())
        self.assertFalse(getattr(a, 'match_opponent_votes', {}))


class WashedChroma(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        base = np.zeros((38, 48, 3), np.float32)
        base[..., 0] = 180; base[..., 1] = 90; base[..., 2] = 60          # a red monster
        self.patch = np.clip(base + rng.normal(0, 25, base.shape), 0, 255).astype(np.float32)

    def test_washed_tile_of_the_right_icon_is_close(self):
        washed = (0.6 * self.patch + 90).astype(np.float32)
        from swmanager.world_arena_adapter import WorldScreenAdapter as W
        self.assertGreater(W.chroma_distance(washed, self.patch), .13)      # the old check failed
        self.assertLess(DenseCatalogPortraits.washed_chroma(washed, self.patch), .02)

    def test_other_element_stays_far(self):
        other = self.patch[..., ::-1].copy()                                # blue variant, same shape
        washed = (0.6 * other + 90).astype(np.float32)
        from swmanager.world_arena_adapter import WorldScreenAdapter as W
        w = DenseCatalogPortraits.washed_chroma(washed, self.patch)
        effective = w if w is not None else W.chroma_distance(washed, self.patch)   # what score() uses
        self.assertGreater(effective, .13)

    def test_pick_tile_is_not_in_the_wash_regime(self):
        dim = (0.46 * self.patch + 3).astype(np.float32)
        self.assertIsNone(DenseCatalogPortraits.washed_chroma(dim, self.patch))
        self.assertIsNone(DenseCatalogPortraits.washed_chroma(self.patch[:5], self.patch))   # size mismatch


def bar_frame(columns, badge=True, track=True):
    im = np.full((562, 1000, 3), 200, np.uint8)                             # light floor
    for x, y in columns:
        im[y:y + 8, x:x + 80] = (60, 200, 40)                              # green HP fill
        if track:
            im[y + 8:y + 12, x:x + 85] = (70, 70, 80)                       # empty gauge track
        if badge:
            im[y - 4:y + 12, x - 26:x - 4] = (40, 40, 120)
            im[y:y + 6, x - 20:x - 10] = (250, 250, 250)                    # level digits
    return im


class AllyColumns(unittest.TestCase):
    COLS = [(96, 280), (270, 300), (495, 310), (730, 290)]

    def test_empty_columns_filled(self):
        units = WorldScreenAdapter.fill_ally_columns(bar_frame(self.COLS), [])
        self.assertEqual(len(units), 4)
        self.assertEqual(sorted(u['bar'][0] for u in units), [96, 270, 495, 730])
        self.assertTrue(all(u['hp'] > .9 for u in units))

    def test_no_badge_or_bright_floor_under_not_a_bar(self):
        self.assertEqual(WorldScreenAdapter.fill_ally_columns(bar_frame(self.COLS, badge=False), []), [])
        self.assertEqual(WorldScreenAdapter.fill_ally_columns(bar_frame(self.COLS, track=False), []), [])

    def test_existing_units_kept_and_at_most_four(self):
        have = [{'id': 'ally:0', 'bar': [99, 284], 'point': [149, 330]}]
        units = WorldScreenAdapter.fill_ally_columns(bar_frame(self.COLS), have)
        self.assertEqual(len(units), 4)
        self.assertIs(units[0], have[0])
        four = [{'id': 'ally:%d' % i, 'bar': [x, y]} for i, (x, y) in enumerate(self.COLS)]
        self.assertIs(WorldScreenAdapter.fill_ally_columns(bar_frame(self.COLS), four), four)

    def test_bar_outside_columns_ignored(self):
        self.assertEqual(WorldScreenAdapter.fill_ally_columns(bar_frame([(380, 300)]), []), [])

    def test_health_live_path_uses_fill_and_survives_errors(self):
        im = bar_frame(self.COLS)
        memo = []
        self.assertEqual(len(WorldScreenAdapter.health(im, memo)), 4)
        self.assertEqual(WorldScreenAdapter.health(im), [])                # no memo: reader unchanged
        orig = WorldScreenAdapter.fill_ally_columns
        try:
            WorldScreenAdapter.fill_ally_columns = staticmethod(lambda *a: 1 / 0)
            logging.disable(logging.ERROR)
            self.assertEqual(WorldScreenAdapter.health(im, []), [])        # error -> bars read above
        finally:
            WorldScreenAdapter.fill_ally_columns = orig
            logging.disable(logging.NOTSET)


def text_bar_frame(x, y, fill=80, badge=True):
    """An ally bar with olive status text over it (strokes above, through and below the bar) + cyan gauge."""
    im = np.full((562, 1000, 3), 200, np.uint8)
    im[y:y + 8, x:x + fill] = (60, 205, 40)                              # bright HP fill
    im[y + 8:y + 8 + 8, x:x + 85] = (40, 170, 220)                       # cyan gauge row(s)
    for sx in range(x - 4, x + 90, 6):
        im[y - 9:y + 18, sx:sx + 2] = (90, 140, 40)                       # olive text strokes
    if badge:
        im[y - 4:y + 12, x - 26:x - 4] = (40, 40, 120)
        im[y:y + 6, x - 20:x - 10] = (250, 250, 250)
    return im


class AllyRowFallback(unittest.TestCase):
    """6. 10:5x: status text merged with the bar (CC too tall) -> per-row coverage, first sighting only."""
    def test_text_over_bar_found_with_bright_fill_hp(self):
        im = text_bar_frame(270, 300, fill=40)
        self.assertEqual(WorldScreenAdapter.fill_ally_columns(im, [], None) and
                         [u['bar'][0] for u in WorldScreenAdapter.ally_rows_fallback(im, [], None)], [270])
        u = WorldScreenAdapter.ally_rows_fallback(im, [], None)[0]
        self.assertAlmostEqual(u['hp'], 40 / 85, delta=.05)                 # not the text's extent

    def test_shape_pass_alone_misses_it(self):
        im = text_bar_frame(270, 300)
        orig = WorldScreenAdapter.ally_rows_fallback
        try:
            WorldScreenAdapter.ally_rows_fallback = staticmethod(lambda *a: [])
            self.assertEqual(WorldScreenAdapter.fill_ally_columns(im, [], None), [])
        finally:
            WorldScreenAdapter.ally_rows_fallback = orig
        self.assertEqual(len(WorldScreenAdapter.fill_ally_columns(im, [], None)), 1)

    def test_column_seen_in_match_not_filled_and_no_badge_nothing(self):
        im = text_bar_frame(270, 300)
        self.assertEqual(WorldScreenAdapter.ally_rows_fallback(im, [], [[272, 305, 1]]), [])
        self.assertEqual(WorldScreenAdapter.ally_rows_fallback(text_bar_frame(270, 300, badge=False), [], None), [])

    def test_row_fallback_error_keeps_column_fill(self):
        orig = WorldScreenAdapter.ally_rows_fallback
        try:
            WorldScreenAdapter.ally_rows_fallback = staticmethod(lambda *a: 1 / 0)
            logging.disable(logging.ERROR)
            self.assertEqual(len(WorldScreenAdapter.fill_ally_columns(bar_frame(AllyColumns.COLS), [], None)), 4)
        finally:
            WorldScreenAdapter.ally_rows_fallback = orig
            logging.disable(logging.NOTSET)


class UidlessPosition(unittest.TestCase):
    """4. Battle: an enemy the tracker gave no uid takes the monster of its fixed back-row position."""
    def adapter(self, banned=('opponent:2',)):
        a = WorldScreenAdapter.__new__(WorldScreenAdapter)
        a.account = 'account1'
        a.match_layout = {'m': 'alternate'}
        a.match_opponents = {'m': {'opponent:0': '10', 'opponent:1': '11', 'opponent:2': '12',
                                   'opponent:3': '13', 'opponent:4': '14'}}
        a.match_banned_slots = {'m': set(banned)}
        return a

    def test_uidless_enemies_named_by_position(self):
        # alternate order 0,1,3,2,4 minus banned 2 -> right->left ranks: 0,1,3,4
        enemies = [{'uid': None, 'point': [790, 175]}, {'uid': None, 'point': [300, 175]}]
        cids = [None, None]
        self.adapter().name_uidless_by_position('m', enemies, cids)
        self.assertEqual(cids, ['10', '14'])

    def test_named_or_uid_enemies_and_held_monsters_untouched(self):
        enemies = [{'uid': 'u1', 'point': [790, 175]}, {'uid': None, 'point': [630, 175]},
                   {'uid': None, 'point': [470, 175]}]
        cids = [None, None, '13']                     # rank 2 (= '13') already on another enemy
        self.adapter().name_uidless_by_position('m', enemies, cids)
        self.assertEqual(cids, [None, '11', '13'])    # the uid enemy is position_identities' job

    def test_far_from_rows_or_unknown_ban_not_named(self):
        enemies = [{'uid': None, 'point': [550, 175]}]      # 79 px from 471 and 628
        cids = [None]
        self.adapter().name_uidless_by_position('m', enemies, cids)
        self.assertEqual(cids, [None])
        enemies = [{'uid': None, 'point': [790, 175]}]
        self.adapter(banned=()).name_uidless_by_position('m', enemies, cids)
        self.assertEqual(cids, [None])                       # the order needs the one banned slot

    def test_ban_choice_used_when_red_mark_unread(self):
        a = self.adapter(banned=())
        a.match_ban_choice = {'m': 'opponent:0'}
        enemies = [{'uid': None, 'point': [790, 175]}]
        cids = [None]
        a.name_uidless_by_position('m', enemies, cids)
        self.assertEqual(cids, ['11'])                       # 0 banned -> rightmost is slot 1


class DenseStoreVotes(unittest.TestCase):
    """5. 10:5x: a slot stored by the dense/catalog path is the slot's first vote; one monster one slot; a banned
    monster is never named by its position (희옥 b35ec96d, 옥절 9231a992, 희옥 01cf4d87)."""
    def setUp(self):
        self.a = WorldScreenAdapter.__new__(WorldScreenAdapter)
        self.a.account = 'account3'
        self.a.roster_match = 'm'
        self.a.match_opponents = {'m': {'opponent:3': '25211', 'opponent:4': '25215'}}   # dense reads

    def roster(self, slot_ids, n=1):
        for _ in range(n):
            self.a.opponent_identities(None, [{'id': s, 'monster_id': c} for s, c in slot_ids.items()], None, stage='pick')
        return self.a.match_opponents['m']

    def test_one_roster_variant_read_does_not_replace_dense_read(self):
        self.assertEqual(self.roster({'opponent:4': '25211'}, 5)['opponent:4'], '25215')

    def test_other_monster_needs_majority_over_dense_read(self):
        self.a.match_opponents['m']['opponent:2'] = '28112'
        self.assertEqual(self.roster({'opponent:2': '16611'})['opponent:2'], '28112')      # 1 : 1 -> first stays
        self.assertEqual(self.roster({'opponent:2': '16611'})['opponent:2'], '16611')      # 2 : 1 -> majority

    def test_monster_never_stored_on_two_slots(self):
        self.a.match_opponents['m'] = {'opponent:3': '25211'}
        store = self.roster({'opponent:3': '25211', 'opponent:4': '25211'})
        self.assertEqual(store, {'opponent:3': '25211'})

    def test_banned_monster_not_named_by_position(self):
        b = UidlessPosition().adapter()                         # alternate, banned slot opponent:2 ('12')
        cids = [None]
        b.name_uidless_by_position('m', [{'uid': None, 'point': [790, 175]}], cids, banned_ids={'10'})
        self.assertEqual(cids, [None])


class VariantSettle(unittest.TestCase):
    """8. 12:2x: every reader's reads of a slot settle its element variant (ban-stage majority, else all-frame
    majority; tie keeps the stored one); other monsters and duplicates stay with the base rules (옥절 b224168a,
    다에 8e972cdf)."""
    def adapter(self, store):
        a = PolicyAdapter.__new__(PolicyAdapter)
        a.account = 'account2'
        a.roster_match = 'm'
        a.match_opponents = {'m': dict(store)}
        return a

    def feed(self, a, reads, stage='pick', n=1):
        for _ in range(n):
            a.settle_element_variants(dict(reads), stage)
        return a.match_opponents['m']

    def test_ban_stage_majority_replaces_first_variant(self):
        a = self.adapter({'opponent:4': '28611'})
        self.feed(a, {'opponent:4': '28611'}, 'pick', 3)
        self.assertEqual(self.feed(a, {'opponent:4': '28613'}, 'ban', 2)['opponent:4'], '28613')
        self.assertEqual(a.match_variant_choice['m']['opponent:4'], '28613')

    def test_draft_majority_without_ban_reads(self):
        a = self.adapter({'opponent:1': '14714'})
        self.feed(a, {'opponent:1': '14714'})
        self.assertEqual(self.feed(a, {'opponent:1': '14712'}, 'pick', 2)['opponent:1'], '14712')

    def test_tie_keeps_stored_variant(self):
        a = self.adapter({'opponent:0': '21214'})
        self.feed(a, {'opponent:0': '21214'}, 'ban')
        self.assertEqual(self.feed(a, {'opponent:0': '21213'}, 'ban')['opponent:0'], '21214')

    def test_other_monster_and_duplicates_untouched(self):
        a = self.adapter({'opponent:2': '28112', 'opponent:1': '14714', 'opponent:3': '14712'})
        self.assertEqual(self.feed(a, {'opponent:2': '33711'}, 'ban', 3)['opponent:2'], '28112')
        self.assertEqual(self.feed(a, {'opponent:1': '14712'}, 'ban', 3)['opponent:1'], '14714')

    def test_roster_vote_keeps_settled_variant(self):
        a = self.adapter({'opponent:4': '28611'})
        self.feed(a, {'opponent:4': '28613'}, 'ban', 2)
        WorldScreenAdapter.opponent_identities(a, None, [{'id': 'opponent:4', 'monster_id': '28611'}], None, stage='pick')
        self.assertEqual(a.match_opponents['m']['opponent:4'], '28613')

    def test_settle_error_keeps_frame_reads_and_fill(self):
        a = self.adapter({'opponent:0': '18611', 'opponent:4': '28613'})
        a._opponent_identities_frame = lambda *args: {'opponent:0': '18611'}
        a.settle_element_variants = lambda *args: 1 / 0
        logging.disable(logging.CRITICAL)
        try:
            out = a.opponent_identities(None, [{'id': 'opponent:0'}, {'id': 'opponent:4'}], None, 'ban')
        finally:
            logging.disable(logging.NOTSET)
        self.assertEqual(out, {'opponent:0': '18611', 'opponent:4': '28613'})


if __name__ == '__main__':
    unittest.main()
