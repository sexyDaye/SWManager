"""2026-12-18 옥절 10:57 (사용자 "라이벌이 계속 몇명씩 남아있고"): seven crystal rivals were ready, five of them in rows
5-10 below the fold. The drain read rows 1-4 only (list and '라이벌' popup) and gave the wings to Amir. Now, only when no
crystal rival is visible, the drain looks below (two slow steps), fights a ready crystal rival there, and once nothing
was found it fights Amir for the rest of the drain without scrolling again. A visible crystal rival never scrolls."""
import time
import unittest
from swmanager.vision import Observation
import test_safety as fixture


def popup(crystal=None, plain=(753, 163), wings=3, rows=None):
    rows = rows if rows is not None else [{'xy': [753, 163], 'ready': True, 'crystal': False}]
    return {'arena_action': 'arena_rival_popup_close', 'arena_xy': [815, 86], 'wings': wings, 'rival_rows': rows,
            'crystal_xy': list(crystal) if crystal else None, 'plain_xy': list(plain) if plain else None,
            'rival_crystal_ready': bool(crystal), 'rival_plain_ready': bool(plain)}


def rivals(crystal=None, plain=(810, 163), wings=3):
    rows = [{'xy': [810, 163], 'ready': True, 'crystal': False}] if plain else []
    if crystal:rows.append({'xy': list(crystal), 'ready': True, 'crystal': True})
    point = crystal or plain
    return {'arena_layout': 'arena_rivals', 'wings': wings, 'rival_rows': rows, 'rival_ready': bool(point),
            'rival_crystal_ready': bool(crystal), 'rival_plain_ready': bool(plain),
            'arena_action': 'arena_challenge', 'arena_xy': list(point) if point else None}


class LookBelow(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True
        self.a.open_completed_badge = lambda *args: False
        self.a.set_phase('drain')
        self.drags = []
        self.f.adb.drag = lambda start, end, duration_ms=None: self.drags.append((start, end))

    def see(self, state, facts, now):
        o = Observation(state, facts, {})
        self.w.rec.observation = o; self.w.streak = 2
        self.a.recent_exit_taps = {}; self.a.last_tap = None
        self.a.rival_scrolled_at = -1e9   # the list has settled between frames
        return self.a.tick(o, now)

    def test_popup_without_visible_crystal_looks_below_and_fights_the_crystal_there(self):
        self.see('arena_rival_popup', popup(), 100)          # first reading: wait for a repeat
        self.assertEqual(self.drags, [])
        self.see('arena_rival_popup', popup(), 102)
        self.assertEqual(self.w.history[-1][1], 'scroll_rivals_down')
        self.assertEqual(len(self.drags), 1)
        below = popup(crystal=(751, 314), plain=None, rows=[{'xy': [751, 314], 'ready': True, 'crystal': True}])
        self.see('arena_rival_popup', below, 106)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_challenge')
        self.assertEqual(self.a.last_tap[1], [751, 314])
        self.assertEqual(self.a.popup_scan, {})

    def test_nothing_below_goes_back_up_to_amir_and_does_not_scroll_again_this_drain(self):
        empty = popup(plain=None, rows=[{'xy': [751, 314], 'ready': False, 'crystal': True}])
        self.see('arena_rival_popup', popup(), 100); self.see('arena_rival_popup', popup(), 102)
        self.see('arena_rival_popup', empty, 106); self.see('arena_rival_popup', empty, 108)
        self.assertEqual([h[1] for h in self.w.history if h[1].startswith('scroll')], ['scroll_rivals_down'] * 2)
        self.see('arena_rival_popup', empty, 112); self.see('arena_rival_popup', empty, 114)
        self.assertTrue(self.a.rivals_below_empty())
        self.assertEqual(self.w.history[-1][1], 'scroll_rivals_up')
        self.see('arena_rival_popup', popup(), 118)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_challenge')
        self.assertEqual(self.a.last_tap[1], [753, 163])
        # next popup of the same drain: Amir at once, no scroll
        self.a.pending_start = False
        scrolls = len(self.drags)
        self.see('arena_rival_popup', popup(), 200)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_challenge')
        self.assertEqual(len(self.drags), scrolls)

    def test_visible_crystal_never_scrolls(self):
        self.see('arena_rival_popup', popup(crystal=(751, 395)), 100)
        self.assertEqual(self.w.history[-1][1], 'arena_rival_popup_challenge')
        self.assertEqual(self.drags, [])

    def test_new_drain_looks_below_again(self):
        self.a.rival_below_empty_at = time.monotonic()
        self.a.set_phase('return'); self.a.set_phase('drain')
        self.assertFalse(self.a.rivals_below_empty())

    def test_rival_list_without_visible_crystal_looks_below_first(self):
        self.see('arena_rivals', rivals(), 100)
        self.see('arena_rivals', rivals(), 102)
        self.assertEqual(self.w.history[-1][1], 'scroll_rivals_down')
        self.see('arena_rivals', rivals(crystal=(810, 324), plain=None), 106)
        self.see('arena_rivals', rivals(crystal=(810, 324), plain=None), 108)
        self.assertEqual(self.w.history[-1][1], 'arena_challenge')
        self.assertEqual(self.a.last_tap[1], [810, 324])

    def test_rival_list_with_visible_crystal_does_not_scroll(self):
        self.see('arena_rivals', rivals(crystal=(810, 405)), 100)
        self.see('arena_rivals', rivals(crystal=(810, 405)), 102)
        self.assertEqual(self.w.history[-1][1], 'arena_challenge')
        self.assertEqual(self.drags, [])


if __name__ == '__main__':
    unittest.main()


class RealRows(unittest.TestCase):
    """옥절 10:55 real list: top shows one ready crystal rival (row 4); one slow swipe shows four more ready ones."""
    def test_rows_read_on_all_profiles(self):
        from pathlib import Path
        from PIL import Image
        from swmanager.vision import Recognizer
        root = Path(__file__).resolve().parents[1]; fix = root / 'tests/fixtures/arena-rival-20261218'
        for a in (1, 2, 3):
            r = Recognizer(root / f'profiles/account{a}.json')
            top = r.recognize(Image.open(fix / 'account2-rivals-top-1055.png').convert('RGB'))
            self.assertEqual((top.state, top.facts['arena_xy']), ('arena_rivals', [810, 405]), a)
            below = r.recognize(Image.open(fix / 'account2-rivals-below-1055.png').convert('RGB'))
            self.assertEqual(below.state, 'arena_rivals', a)
            self.assertEqual([(x['ready'], x['crystal']) for x in below.facts['rival_rows']], [(True, True)] * 4, a)
