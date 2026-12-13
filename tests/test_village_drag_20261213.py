"""2026-12-13 15:56 칸다소바 (also 12-09 20:00 다에, fixed by hand then): the village camera had moved and the
portal sat under the bottom menu ('전투'), so the map route reached a single-battle preparation and the request
stopped repeat_facility_not_found. The bot now drags the village up from verified empty ground (max 2)."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from swmanager.dungeons import transition
from swmanager.vision import Recognizer
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
HIDDEN = ROOT / 'tests/data/hunik-village-20261213/portal-hidden-1000.png'
PROFILES = ('account1', 'account2', 'account3')


def worker(action='dungeon:giant', single_prep=False):
    t = {'id': 'morning-x-death', 'action': action, 'phase': 'requested'}
    if single_prep:t['single_prep'] = True
    return SimpleNamespace(remote_ticket=t, expected=None, hold_blocks_restart=lambda o: False)


def obs(state, **facts):
    return SimpleNamespace(state=state, facts=facts)


class Route(unittest.TestCase):
    def test_hidden_portal_is_read_with_empty_ground_on_every_profile(self):
        im = Image.open(HIDDEN).convert('RGB')
        for a in PROFILES:
            o = Recognizer(ROOT / f'profiles/{a}.json').recognize(im)
            self.assertEqual((o.state, o.facts.get('menu'), o.facts.get('facility_button')),
                             ('dungeon_home', 'basic', None), a)
            self.assertEqual(o.facts.get('deselect_xy'), [305, 420], a)

    def test_map_route_first_then_two_drags_before_stopping(self):
        home = obs('dungeon_home', menu='basic', facility_button=None, deselect_xy=[305, 420])
        self.assertEqual(transition(worker(), home), ('open_battle_map', {'dungeon_map'}))   # 11-21 route kept
        w = worker(single_prep=True)                                     # the map gave a single-battle prep
        self.assertEqual(transition(w, home), ('village_drag_up', {'dungeon_home'}))
        self.assertEqual(transition(w, home), ('village_drag_up', {'dungeon_home'}))
        with self.assertRaisesRegex(ValueError, 'repeat_facility_not_found'):transition(w, home)

    def test_portal_found_after_the_drag_is_tapped(self):
        w = worker(single_prep=True)
        transition(w, obs('dungeon_home', menu='basic', facility_button=None, deselect_xy=[305, 420]))
        self.assertEqual(transition(w, obs('dungeon_home', menu='basic', facility_button=[600, 380]))[0],
                         'select_battle_facility')

    def test_no_empty_ground_no_drag(self):
        with self.assertRaisesRegex(ValueError, 'repeat_facility_not_found'):
            transition(worker(single_prep=True), obs('dungeon_home', menu='basic', facility_button=None))


class EngineDrag(unittest.TestCase):
    def test_drag_starts_on_empty_ground_and_moves_up_without_a_tap(self):
        im = Image.open(HIDDEN).convert('RGB')
        for a in PROFILES:
            f = fixture.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
            w = f.w; w.rec = Recognizer(ROOT / f'profiles/{a}.json'); f.adb.capture = lambda: im
            drags = []
            f.adb.drag = lambda start, end, duration_ms=None: drags.append((tuple(start), tuple(end)))
            w.remote_ticket = {'id': 'morning-x-death', 'action': 'dungeon:giant', 'phase': 'requested',
                               'expires': 999999999, 'callback': lambda *args: None, 'single_prep': True}
            o = w.rec.recognize(im)
            with patch.object(w.rec, 'recognize', side_effect=[o, o, o]):
                w.tick(20); w.tick(20.1)
            self.assertEqual(w.last_action, 'village_drag_up', a)
            self.assertEqual(drags, [((305, 420), (305, 270))], a)
            self.assertFalse(f.adb.taps, a)


if __name__ == '__main__':
    unittest.main()
