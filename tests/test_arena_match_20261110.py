"""User rule 2026-11-10: rivals only for crystals; the remaining wings go to the '대전'
list, fighting only defences of three or fewer, refreshing the list when a page is done.
A viewed user (fought or skipped, won or lost) is never opened again on that list."""
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from PIL import Image
from swmanager.vision import Recognizer, Observation
from swmanager.arena_match import MatchVision, same_user
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'evidence/arena-match-20261110'
SPEC = json.loads((ROOT / 'profiles/templates/arena/match/match.json').read_text(encoding='utf8'))


def shot(name):
    return Image.open(FIX / f'{name}.png').convert('RGB')


class MatchScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec = Recognizer(ROOT / 'profiles/account1.json')

    def test_list_dialogs_and_defender_counts(self):
        o = self.rec.recognize(shot('m1'))
        self.assertEqual((o.state, len(o.facts['match_rows']), o.facts['wings']), ('arena_match', 4, 0))
        self.assertEqual(self.rec.recognize(shot('r2')).state, 'arena_refresh_wait')
        self.assertEqual(self.rec.recognize(shot('m2')).state, 'arena_no_wings')
        counts = [self.rec.recognize(shot(n)).facts.get('defenders') for n in ('i1', 'i2', 'i3', 'i4')]
        self.assertEqual(counts, [4, 1, 4, 1])

    def test_refresh_dialog_exposes_only_its_close_button(self):
        f = self.rec.recognize(shot('r2')).facts
        self.assertEqual(f['close_xy'], [733, 117])
        self.assertIsNone(f['arena_action'])          # '즉시 갱신 (크리스탈 10)' is never a control
        self.assertNotIn('refresh_xy', f)

    def test_row_key_tells_users_apart_and_survives_a_scroll(self):
        norm = lambda n: shot(n).resize((1000, 562), Image.Resampling.LANCZOS)
        m1, m4 = norm('m1'), norm('m4')
        keys = [MatchVision.row_key(m1, y) for y in (217, 298, 379)]
        for i, key in enumerate(keys):
            self.assertFalse(same_user(key, keys[:i] + keys[i + 1:]))
        self.assertTrue(same_user(MatchVision.row_key(m4, 222), [MatchVision.row_key(m1, 459)]))   # El.Lucifer


class MatchDrainTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True
        self.w.device.drag = Mock(return_value=True)
        self.w.rec.arena = SimpleNamespace(match=SimpleNamespace(spec=SPEC))
        self.w.cfg['arena_rival_search'] = True   # the '대전' list order (off by default since 2026-12-15)
        self.list_image = self.w.last_image = shot('m1')
        self.a.set_phase('drain')
        # m1 also shows the completed-repeat icon; pressing it first is covered
        # by test_lobby_badge_20261113. These tests exercise the match list.
        self.a.open_completed_badge = lambda *args: False

    def see(self, state, facts, now, settled=True):
        o = Observation(state, facts, {})
        self.w.rec.observation = o; self.w.streak = 2
        self.w.last_image = self.list_image       # live: the frame the observation came from
        if settled:
            self.a.rival_scrolled_at = -1e9
            self.a.tick(o, now)
        self.a.recent_exit_taps = {}
        return self.a.tick(o, now)

    def rows(self, wings=3, ys=(217, 298, 379, 459)):
        return {'refresh_xy': [771, 135], 'arena_action': None, 'arena_xy': None, 'wings': wings,
                'match_rows': [{'xy': [810, y]} for y in ys]}

    def rivals_without_crystal(self):
        rows = [{'xy': [810, 163], 'ready': True, 'crystal': False}, {'xy': [808, 314], 'ready': False, 'crystal': True}]
        return {'arena_layout': 'arena_rivals', 'wings': 4, 'rival_rows': rows, 'rival_ready': True,
                'rival_crystal_ready': False, 'rival_plain_ready': True,
                'arena_action': 'arena_challenge', 'arena_xy': [810, 163]}

    def test_no_crystal_rival_opens_the_match_list_instead_of_amir(self):
        for now in (100, 104):
            self.see('arena_rivals', self.rivals_without_crystal(), now)
            self.assertEqual(self.w.last_action, 'scroll_rivals_down')
        self.see('arena_rivals', self.rivals_without_crystal(), 108)
        self.assertEqual(self.w.last_action, 'arena_match_tab')
        self.assertTrue(self.a.match_scan['rivals_done'])

    def test_each_user_is_viewed_once_and_only_small_defences_are_fought(self):
        self.see('arena_match', self.rows(), 100)
        self.assertEqual(self.w.last_action, 'arena_match_view')
        prep = {'arena_action': 'arena_start', 'arena_xy': [867, 394], 'defenders': 4}
        self.see('arena_preparation', prep, 104, settled=False)
        self.assertEqual(self.w.last_action, 'arena_match_skip')
        self.assertFalse(self.a.pending_start)
        self.see('arena_match', self.rows(), 108)                       # same list: the next user
        self.assertEqual(self.w.last_action, 'arena_match_view')
        self.assertEqual(len(self.a.match_scan['checked']), 1)
        self.see('arena_preparation', {**prep, 'defenders': 1}, 112, settled=False)
        self.assertEqual(self.w.last_action, 'arena_match_view')        # 2026-11-30: defence read on two equal frames
        self.see('arena_preparation', {**prep, 'defenders': 1}, 113, settled=False)
        self.assertEqual(self.w.last_action, 'arena_start')
        self.assertTrue(self.a.pending_start)
        self.assertEqual(len(self.a.match_scan['checked']), 2)          # fought users are remembered too (win or loss)

    def test_page_done_scrolls_then_refreshes_and_waits_out_the_cooldown(self):
        from swmanager.arena_match import MatchVision
        norm = self.w.last_image.resize((1000, 562), Image.Resampling.LANCZOS)
        self.a.match_scan = {'rivals_done': True, 'idle_scrolls': 3,
                             'checked': [MatchVision.row_key(norm, y) for y in (217, 298, 379)]}
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 100)
        self.assertEqual(self.w.last_action, 'arena_match_refresh')
        self.see('arena_refresh_wait', {'close_xy': [733, 117], 'arena_action': None, 'arena_xy': None}, 104, settled=False)
        self.assertEqual(self.w.last_action, 'arena_refresh_close')
        taps = len(self.f.adb.taps)
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 110)     # cooldown: no refresh, no crystals
        self.assertEqual(len(self.f.adb.taps), taps)
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 104 + 130)
        self.assertEqual(self.w.last_action, 'arena_match_refresh')

    def test_next_refresh_waits_for_the_game_cooldown_not_a_dialog(self):
        """2026-11-13 17:18 account2: refresh at :09, retry at :44 hit the dialog,
        then a blind 125 s wait. Now the 120 s cooldown runs from the real refresh."""
        from swmanager.arena import MATCH_REFRESH_COOLDOWN_SECONDS as C
        from swmanager.arena_match import MatchVision
        norm = self.w.last_image.resize((1000, 562), Image.Resampling.LANCZOS)
        done = lambda: [MatchVision.row_key(norm, y) for y in (217, 298, 379)]
        self.a.match_scan = {'rivals_done': True, 'idle_scrolls': 3, 'checked': done()}
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 100)
        self.assertEqual(self.w.last_action, 'arena_match_refresh')
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 102)       # new list: one real refresh
        self.assertEqual(self.a.match_scan['refreshes'], 1)
        self.assertEqual(self.a.match_scan['refresh_after'], 100 + C)
        self.a.match_scan = {**self.a.match_scan, 'idle_scrolls': 3, 'checked': done()}
        taps = len(self.f.adb.taps)
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 140)       # page done, cooldown running
        self.assertEqual(len(self.f.adb.taps), taps)
        view = self.w.arena_refresh_view()
        self.assertEqual((view['count'], view['max']), (1, 3)); self.assertIsNotNone(view['ready_at'])
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 100 + C)
        self.assertEqual(self.w.last_action, 'arena_match_refresh')

    def test_dialog_waits_only_the_rest_of_the_known_cooldown(self):
        from swmanager.arena import MATCH_REFRESH_COOLDOWN_SECONDS as C
        self.a.match_scan = {'rivals_done': True, 'refreshed_at': 100}
        self.see('arena_refresh_wait', {'close_xy': [733, 117], 'arena_action': None, 'arena_xy': None}, 135, settled=False)
        self.assertEqual(self.a.match_scan['refresh_after'], 100 + C)

    def test_manager_shows_the_countdown(self):
        import time
        from swmanager.reports import arena_activity
        text = arena_activity({'state': 'arena_match', 'arena_refresh': {'ready_at': time.time() + 37.2, 'count': 1, 'max': 3}})
        self.assertIn('갱신 1/3회', text); self.assertIn('38초 후 갱신', text)
        text = arena_activity({'state': 'arena_match', 'arena_refresh': {'ready_at': time.time() - 1, 'count': 2, 'max': 3}})
        self.assertIn('갱신 가능', text)

    def test_refreshed_list_forgets_the_old_users(self):
        self.a.match_scan = {'rivals_done': True, 'refresh_pending': True, 'idle_scrolls': 3, 'checked': ['x']}
        self.see('arena_match', self.rows(), 100)
        self.assertEqual(self.w.last_action, 'arena_match_view')
        self.assertEqual(self.a.match_scan['checked'], [])

    def test_no_wings_returns_to_the_dungeon(self):
        self.see('arena_match', self.rows(wings=0), 100)
        self.assertEqual(self.a.phase, 'return')

    def test_lobby_after_rivals_goes_to_match_list(self):
        self.a.match_scan = {'rivals_done': True}
        self.see('arena_lobby', {'arena_action': 'arena_rivals', 'arena_xy': [860, 354], 'wings': 3}, 100, settled=False)
        self.assertEqual(self.w.last_action, 'arena_match_open')

    # User rule 2026-11-11: three consecutive REAL refreshes, each scrolled to the
    # bottom without a defence of three or fewer, send the remaining wings to Amir.
    def full_page(self, scan):
        from swmanager.arena_match import MatchVision
        norm = self.list_image.resize((1000, 562), Image.Resampling.LANCZOS)
        return {**scan, 'idle_scrolls': 3, 'checked': [MatchVision.row_key(norm, y) for y in (217, 298, 379)]}

    def test_cooldown_dialog_is_not_a_refresh(self):
        self.a.match_scan = self.full_page({'rivals_done': True, 'refreshes': 2})
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 100)
        self.assertEqual(self.w.last_action, 'arena_match_refresh')          # 2 < 3: refresh again
        self.see('arena_refresh_wait', {'close_xy': [733, 117], 'arena_action': None, 'arena_xy': None}, 104, settled=False)
        self.assertEqual(self.a.match_scan.get('refreshes'), 2)              # blocked by the timer: not counted

    def test_third_refreshed_list_scanned_without_target_goes_to_amir(self):
        self.a.match_scan = {'rivals_done': True, 'refreshes': 2, 'refresh_pending': True}
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 100)          # the 3rd new list appears
        self.assertEqual(self.a.match_scan['refreshes'], 3)
        self.assertEqual(self.w.last_action, 'arena_match_view')             # it is still searched first
        self.a.match_scan = self.full_page(self.a.match_scan)                # ...to the bottom, nothing
        self.see('arena_match', self.rows(ys=(217, 298, 379)), 110)
        self.assertEqual(self.w.last_action, 'arena_rivals_tab')
        self.assertTrue(self.a.match_scan['amir'])
        for now in (120, 124):                                               # crystal rivals checked once more
            self.see('arena_rivals', self.rivals_without_crystal(), now)
            self.assertEqual(self.w.last_action, 'scroll_rivals_down')
        self.see('arena_rivals', self.rivals_without_crystal(), 128)
        self.assertEqual(self.w.last_action, 'arena_challenge')              # Amir, never back to the list
        prep = {'arena_action': 'arena_start', 'arena_xy': [867, 394], 'defenders': 4}
        self.see('arena_preparation', prep, 136, settled=False)
        self.assertEqual(self.w.last_action, 'arena_start')                  # Amir's 4 monsters: fight, not skip

    def test_a_found_target_resets_the_refresh_count(self):
        self.a.match_scan = {'rivals_done': True, 'refreshes': 2}
        self.see('arena_match', self.rows(), 100)
        self.see('arena_preparation', {'arena_action': 'arena_start', 'arena_xy': [867, 394], 'defenders': 2}, 104, settled=False)
        self.see('arena_preparation', {'arena_action': 'arena_start', 'arena_xy': [867, 394], 'defenders': 2}, 105, settled=False)
        self.assertEqual(self.w.last_action, 'arena_start')               # 2026-11-30: two equal defence frames
        self.assertEqual(self.a.match_scan['refreshes'], 0)

    # User 2026-11-11: in a '대전' fight auto battle spread its attacks; focus
    # the weakest enemy, and the next weakest after a kill.
    def battle_frame(self, name):
        root = Path(__file__).resolve().parents[1] / 'data-runtime/screens'
        path = root / name
        if not path.exists():
            self.skipTest('live battle evidence not present')
        return Image.open(path).convert('RGB')

    def test_match_fight_focuses_the_weakest_enemy_once(self):
        frame = self.battle_frame('4fbc1a512bc94b3a91e388dc752b8ba6/904293a444474ac190ceb6e25aa15a2f.png')
        self.w.store.flag(self.w.id, 'arena_match_fought', {'key': {'shape': [1, 1], 'bits': 'AA=='}, 'at': 1.0})
        self.a.auto_clicked = True; self.a.last_input = 0
        self.list_image = frame
        # 2026-11-19: the enemy bars must be seen on two frames before a tap.
        self.see('arena_battle', {'arena_action': None, 'arena_xy': None}, 99, settled=False)
        self.see('arena_battle', {'arena_action': None, 'arena_xy': None}, 100, settled=False)
        self.assertEqual(self.w.last_action, 'arena_focus_target')
        x, y = self.f.adb.taps[-1]
        self.assertEqual((x, y), (round(525 * 32 / 1000), round(149 * 32 / 562)))   # the 27 px bar (fake 32x32 device)
        taps = len(self.f.adb.taps)
        self.see('arena_battle', {'arena_action': None, 'arena_xy': None}, 110, settled=False)
        self.assertEqual(len(self.f.adb.taps), taps)                          # same enemies: no second tap

    def test_match_fight_on_unrecognized_battle_frames_still_focuses_all_accounts(self):
        # 2026-11-19: most match-battle frames read 'unknown' (skill effects).
        qa = Path(__file__).resolve().parents[1] / 'qa-native/arena-focus-20261119'
        for account, name, bars in (('account1', 'account1-1119-192447-2e-509x100.png', 2),
                                    ('account2', 'account2-1119-191441-3e-337x87.png', 3),
                                    ('account3', 'account1-1119-192447-2e-509x100.png', 2)):
            with self.subTest(account=account):
                self.w.id = account; self.a.focus = None
                self.w.store.flag(account, 'arena_match_fought', {'key': {'shape': [1, 1], 'bits': 'AA=='}, 'at': float(len(account))})
                self.a.auto_clicked = True; self.a.reward_clicked = False; self.a.last_input = 0
                self.list_image = Image.open(qa / name).convert('RGB')
                taps = len(self.f.adb.taps)
                self.see('unknown', {}, 200, settled=False)
                self.assertEqual(len(self.f.adb.taps), taps)          # first sighting only
                self.see('unknown', {}, 201, settled=False)
                self.assertEqual(self.w.last_action, 'arena_focus_target')
                self.assertEqual(self.a.focus['count'], bars)

    def test_unknown_frames_never_focus_outside_a_match_battle(self):
        qa = Path(__file__).resolve().parents[1] / 'qa-native/arena-focus-20261119'
        self.list_image = Image.open(qa / 'account1-1119-192447-2e-509x100.png').convert('RGB')
        for setup in ({'auto': False, 'fought': {'key': {'shape': [1, 1], 'bits': 'AA=='}, 'at': 1.0}},
                      {'auto': True, 'fought': {}}):
            self.a.focus = None; self.a.auto_clicked = setup['auto']; self.a.reward_clicked = False; self.a.last_input = 0
            self.w.store.flag(self.w.id, 'arena_match_fought', setup['fought'])
            taps = len(self.f.adb.taps)
            self.see('unknown', {}, 300, settled=False); self.see('unknown', {}, 301, settled=False)
            self.assertEqual(len(self.f.adb.taps), taps)

    def test_rival_fight_is_not_focused(self):
        frame = self.battle_frame('4fbc1a512bc94b3a91e388dc752b8ba6/904293a444474ac190ceb6e25aa15a2f.png')
        self.w.store.flag(self.w.id, 'arena_match_fought', {})
        self.a.auto_clicked = True; self.a.last_input = 0; self.list_image = frame
        taps = len(self.f.adb.taps)
        self.see('arena_battle', {'arena_action': None, 'arena_xy': None}, 100, settled=False)
        self.assertEqual(len(self.f.adb.taps), taps)


if __name__ == '__main__':
    unittest.main()


class RefreshCountKept(unittest.TestCase):
    """User 2026-11-13: the real-refresh count (3 -> Amir) is kept until the Arena
    is left, also across a dungeon settlement in between and a restart."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle

    def test_kept_through_a_dungeon_break_and_a_restart_reset_on_leaving(self):
        from swmanager.arena import ArenaCycle
        self.a.set_phase('drain')
        self.a.match_scan = {'refreshes': 2, 'checked': ['x'], 'refresh_after': 5}
        self.a.set_phase('')            # completed icon pressed: dungeon settlement
        self.a.set_phase('probe'); self.a.set_phase('drain')
        self.assertEqual(self.a.match_scan, {'refreshes': 2})
        again = ArenaCycle(self.w)      # manager restart
        self.assertEqual(again.match_scan.get('refreshes'), 2)
        self.a.match_scan = {'refreshes': 3, 'amir': True}
        self.a.set_phase('return')      # wings spent: the Arena is left
        self.assertEqual(self.a.match_scan, {})
        self.assertEqual(ArenaCycle(self.w).match_scan, {})
