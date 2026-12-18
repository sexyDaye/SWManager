"""2026-12-14 game update (user: "아레나는 이제 라이벌 버튼을누르면 이어서 진행할수있어"). A rival battle now ends
on VICTORY/아레나 with '라이벌' and '그만하기'. '라이벌' opens a rival popup (same rows as the old list, 64 px to the
left); the chosen rival is fought with the same deck, auto kept. Before this the screen was unknown and
다에 18:39·21:04, 옥절 21:00 stopped with arena_navigation_unverified."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from PIL import Image
from swmanager.vision import Recognizer, Observation
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
SHOT = ROOT / 'tests/fixtures/arena-rival-20261214/account1-rival-result.png'
POPUP = ROOT / 'tests/fixtures/arena-rival-20261214/account1-rival-popup.png'
NOT_READY = ROOT / 'tests/fixtures/arena-rival-20261214/account1-rival-not-ready.png'
CONFIRM = ROOT / 'tests/fixtures/arena-rival-20261214/account2-rival-confirm.png'
CONFIRM_FACTS = {'arena_action': 'arena_rival_confirm_no', 'arena_xy': [588, 371], 'yes_xy': [411, 371]}
FACTS = {'arena_action': 'arena_rival_stop', 'arena_xy': [680, 305], 'continue_xy': [320, 305]}


class RivalResultScreen(unittest.TestCase):
    def test_all_three_profiles_read_the_screen_and_its_wings(self):
        image = Image.open(SHOT).convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            o = Recognizer(ROOT / f'profiles/{account}.json').recognize(image)
            self.assertEqual(o.state, 'arena_rival_result', account)
            self.assertEqual((o.facts['wings'], o.facts['arena_xy'], o.facts['continue_xy']), (3, [680, 305], [320, 305]))

    def test_rival_popup_rows(self):
        image = Image.open(POPUP).convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            o = Recognizer(ROOT / f'profiles/{account}.json').recognize(image)
            self.assertEqual(o.state, 'arena_rival_popup', account)
            f = o.facts
            self.assertEqual((f['wings'], f['arena_xy'], f['plain_xy'], f['crystal_xy']), (2, [815, 86], [753, 163], None))
            self.assertEqual([r['ready'] for r in f['rival_rows']], [True, False, False, False, False])

    def test_not_ready_rival_notice(self):
        image = Image.open(NOT_READY).convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            o = Recognizer(ROOT / f'profiles/{account}.json').recognize(image)
            self.assertEqual((o.state, o.facts['arena_xy']), ('arena_rival_not_ready', [499, 339]), account)


    def test_keep_deck_confirm_after_the_popup_choice(self):
        # 2026-12-14 21:59 옥절: '이대로 전투를 시작하시겠습니까?' [예]/[아니오] was unknown -> paused 22:09.
        image = Image.open(CONFIRM).convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            o = Recognizer(ROOT / f'profiles/{account}.json').recognize(image)
            self.assertEqual(o.state, 'arena_rival_confirm', account)
            self.assertEqual({k: o.facts[k] for k in CONFIRM_FACTS}, CONFIRM_FACTS)


class RivalResultDecision(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True
        self.a.open_completed_badge = lambda *args: False
        self.a.set_phase('drain')
        # 2026-12-18: these cases are about the result/popup controls; the rows below the fold were already looked at
        # this drain (the look-below scan has its own tests in test_arena_rival_below_20261218).
        import time; self.a.rival_below_empty_at = time.monotonic()
        self.a.pending_start = True; self.a.reward_clicked = True; self.a.auto_clicked = True; self.a.prebattle_wings = 4

    def see(self, state, facts, now):
        o = Observation(state, facts, {})
        self.w.rec.observation = o; self.w.streak = 2
        self.a.recent_exit_taps = {}
        return self.a.tick(o, now)

    def result(self, wings=3):
        return {**FACTS, 'wings': wings}

    def popup(self, crystal=None, plain=(753, 163), wings=3):
        return {'arena_action': 'arena_rival_popup_close', 'arena_xy': [815, 86], 'wings': wings, 'rival_rows': [],
                'crystal_xy': list(crystal) if crystal else None, 'plain_xy': list(plain) if plain else None,
                'rival_crystal_ready': bool(crystal), 'rival_plain_ready': bool(plain)}

    def test_amir_mode_opens_the_popup_and_fights_amir(self):
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_result', self.result(3), 100)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_continue')
        self.see('arena_rival_popup', self.popup(), 102)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_challenge')
        self.assertTrue(self.a.pending_start)
        self.assertEqual(self.a.prebattle_wings, 3)
        self.assertFalse(self.a.reward_clicked)

    def test_popup_prefers_a_ready_crystal_rival(self):
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_popup', self.popup(crystal=(751, 314)), 100)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_challenge')
        self.assertEqual(self.a.last_tap[1], [751, 314])

    def test_popup_without_amir_mode_or_wings_closes_and_is_not_reopened(self):
        self.w.cfg['arena_rival_search'] = True   # old search order: Amir mode required
        self.a.match_scan = {}
        self.see('arena_rival_popup', self.popup(), 100)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_close')
        self.assertFalse(self.a.pending_start and self.a.prebattle_wings == 3)
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_result', self.result(3), 104)     # back on the result right after a close
        self.assertEqual(self.w.history[-1][1], 'arena_rival_stop')
        self.see('arena_rival_popup', self.popup(wings=0), 200)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_close')

    def test_before_the_match_list_is_done_it_stops_so_crystal_and_match_order_decides(self):
        self.w.cfg['arena_rival_search'] = True   # old search order: Amir mode required
        self.a.match_scan = {}
        self.see('arena_rival_result', self.result(3), 100)
        self.assertEqual(self.w.last_action, 'arena_rival_stop')
        self.assertEqual(self.w.history[-1][1], "arena_rival_stop")

    def test_no_wings_or_unread_wings_stop(self):
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_result', self.result(0), 100)
        self.assertEqual(self.w.last_action, 'arena_rival_stop')
        self.see('arena_rival_result', {**FACTS}, 110)
        self.assertEqual(self.w.last_action, 'arena_rival_stop')

    def test_return_phase_closes_the_popup(self):
        self.a.match_scan = {'amir': True}
        self.a.set_phase('return')
        self.see('arena_rival_popup', self.popup(), 100)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_close')

    def test_return_phase_and_a_returning_request_stop(self):
        self.a.match_scan = {'amir': True}
        self.a.set_phase('return')
        self.see('arena_rival_result', self.result(3), 100)
        self.assertEqual(self.w.last_action, 'arena_rival_stop')

    def test_activity_switch_stops(self):
        self.a.match_scan = {'amir': True}
        self.w.activity = SimpleNamespace(active=True)
        o = Observation('arena_rival_result', self.result(3), {})
        self.w.rec.observation = o; self.w.streak = 2
        self.a.rival_result(o, 100)
        self.assertEqual(self.w.last_action, 'arena_rival_stop')

    def test_preparation_after_continue_starts_once(self):
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_popup', self.popup(), 100)
        prep = {'arena_action': 'arena_start', 'arena_xy': [867, 394], 'defenders': 4}
        self.see('arena_preparation', prep, 102)
        self.assertEqual(self.w.last_action, 'arena_start')
        taps = len(self.f.adb.taps)
        self.see('arena_preparation', prep, 106)
        self.assertEqual(len(self.f.adb.taps), taps)

    def test_back_on_the_list_without_a_battle_is_not_awaited(self):
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_popup', self.popup(), 100)
        rows = [{'xy': [810, 163], 'ready': True, 'crystal': False}]
        rivals = {'arena_layout': 'arena_rivals', 'wings': 3, 'rival_rows': rows, 'rival_ready': True,
                  'rival_crystal_ready': False, 'rival_plain_ready': True,
                  'arena_action': 'arena_challenge', 'arena_xy': [810, 163]}
        self.a.rival_scrolled_at = -1e9
        self.see('arena_rivals', rivals, 110)
        self.assertFalse(self.a.pending_start)

    def test_lingering_frame_never_gets_a_second_stop_within_three_seconds(self):
        # 2026-12-14 21:08 다에: two '그만하기' 0.55 s apart, the second hit a not-ready rival row.
        self.a.match_scan = {}
        self.see('arena_rival_result', self.result(3), 100)
        taps = len(self.f.adb.taps)
        self.a.last_input = -1e9           # even when another caller's clock lets the spacing pass
        self.see('arena_rival_result', self.result(3), 100.6)
        self.assertEqual(len(self.f.adb.taps), taps)

    def test_not_ready_notice_is_closed_in_drain_and_return(self):
        facts = {'arena_action': 'arena_rival_not_ready_close', 'arena_xy': [499, 339]}
        self.see('arena_rival_not_ready', facts, 100)
        self.assertEqual(self.w.last_action, 'arena_rival_not_ready_close')
        self.a.set_phase('return'); self.a.last_tap = None
        self.see('arena_rival_not_ready', facts, 110)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_not_ready_close')

    def test_saved_start_with_unchanged_wings_is_cleared_after_a_minute(self):
        # 2026-12-14 21:35 다에: pending_start, reward not clicked, prebattle 2, list shows 2 -> waited for good.
        self.a.reward_clicked = False; self.a.prebattle_wings = 2; self.a.last_input = 100
        rows = [{'xy': [810, 163], 'ready': True, 'crystal': False}]
        rivals = {'arena_layout': 'arena_rivals', 'wings': 2, 'rival_rows': rows, 'rival_ready': True,
                  'rival_crystal_ready': False, 'rival_plain_ready': True,
                  'arena_action': 'arena_challenge', 'arena_xy': [810, 163]}
        self.a.rival_scrolled_at = -1e9
        self.see('arena_rivals', rivals, 130)
        self.assertTrue(self.a.pending_start)          # within a minute: may still be the start's transition
        self.see('arena_rivals', rivals, 170)
        self.assertFalse(self.a.pending_start)

    def test_three_ignored_taps_pause(self):
        self.a.match_scan = {}
        for i in range(4):
            self.a.last_tap = None
            self.see('arena_rival_result', self.result(3), 100 + 5 * i)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.w.reason, 'arena_navigation_unverified')

    def test_popup_choice_then_keep_deck_confirm_yes(self):
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_popup', self.popup(), 100)
        self.see('arena_rival_confirm', dict(CONFIRM_FACTS), 102)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_confirm_yes')
        self.assertTrue(self.a.pending_start)

    def test_confirm_without_our_recent_choice_says_no(self):
        # After a restart (no choice in memory) or a minute later: '아니오', nothing awaited.
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_confirm', dict(CONFIRM_FACTS), 100)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_confirm_no')
        self.assertTrue(self.a.pending_start)      # not our popup start: the saved battle start is left alone
        self.see('arena_rival_popup', self.popup(), 103)
        self.see('arena_rival_confirm', dict(CONFIRM_FACTS), 200)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_confirm_no')
        self.assertFalse(self.a.pending_start)

    def test_confirm_in_return_phase_or_activity_switch_says_no(self):
        self.a.match_scan = {'amir': True}
        self.see('arena_rival_popup', self.popup(), 100)
        self.w.activity = SimpleNamespace(active=True)
        self.see('arena_rival_confirm', dict(CONFIRM_FACTS), 102)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_confirm_no')
        self.a.set_phase('return'); self.a.last_tap = None
        self.see('arena_rival_confirm', dict(CONFIRM_FACTS), 110)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_confirm_no')

    def test_default_no_search_rival_button_continues_without_amir_mode(self):
        # User 2026-12-15: "라이벌 그냥버튼누르면 다음라이벌자동매칭인데 왜커서내리면서 찾고있꼬".
        self.a.match_scan = {}
        self.see('arena_rival_result', self.result(3), 100)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_continue')
        self.see('arena_rival_popup', self.popup(), 102)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_challenge')

    def test_default_rival_list_challenges_the_top_ready_rival_without_scrolling(self):
        self.a.pending_start = False; self.a.reward_clicked = False; self.a.prebattle_wings = None
        self.w.device.drag = Mock(return_value=True)
        rows = [{'xy': [810, 163], 'ready': True, 'crystal': False}, {'xy': [808, 244], 'ready': False, 'crystal': True}]
        rivals = {'arena_layout': 'arena_rivals', 'wings': 5, 'rival_rows': rows, 'rival_ready': True,
                  'rival_crystal_ready': False, 'rival_plain_ready': True,
                  'arena_action': 'arena_challenge', 'arena_xy': [810, 163]}
        self.a.rival_scrolled_at = -1e9
        for t in (100, 103, 106):
            self.see('arena_rivals', rivals, t)
        names = [h[1] for h in self.w.history]
        self.assertIn('arena_challenge', names)
        self.assertFalse([n for n in names if n.startswith('scroll_rivals') or n == 'arena_match_tab'])

    def test_engine_outside_the_cycle_presses_stop_only(self):
        self.w.cfg['arena_rivals_enabled'] = False
        self.a.set_phase('')
        self.a.request = None
        self.f.screen('arena_rival_result', self.result(3), 100)
        names = [h[1] for h in self.w.history]
        self.assertIn('arena_rival_stop', names)
        self.assertNotIn('arena_rival_continue', names)


if __name__ == '__main__':
    unittest.main()
