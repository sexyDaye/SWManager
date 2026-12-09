"""2026-11-30 23:22 account3 (also 2026-11-26 21:07 account2): energy hold released at 50,
the village portal was not recognised (an exploration '탐색전투' badge and timer sat on it),
so the world-map route opened a SINGLE-battle preparation without the '연속 전투' box ->
unknown -> unknown_screen_persisted (repeated after every restart). All accounts."""
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager.dungeons import transition
from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'evidence' / 'facility-exploring-20261130'


def worker(action='dungeon:death', phase='requested', initial=True):
    return SimpleNamespace(remote_ticket={'id': 'initial', 'action': action, 'phase': phase, 'initial': initial},
                           expected=None, hold_blocks_restart=lambda o: False)


def obs(state, **facts):
    return SimpleNamespace(state=state, facts=facts)


class Recognition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = {a: Recognizer(ROOT / f'profiles/account{a}.json') for a in (1, 2, 3)}

    def see(self, account, name):
        return self.r[account].recognize(Image.open(FIX / f'{name}.png').convert('RGB'))

    def test_portal_with_exploration_badge_is_found_on_every_account(self):
        for a in (1, 2, 3):
            for name in ('account3-village-exploring-1', 'account3-village-exploring-5'):
                with self.subTest(account=a, frame=name):
                    o = self.see(a, name)
                    self.assertEqual((o.state, o.facts.get('menu'), o.facts.get('facility_button')),
                                     ('dungeon_home', 'basic', [444, 255]))

    def test_single_battle_preparation_is_known_and_never_a_repeat(self):
        for a in (1, 2, 3):
            with self.subTest(account=a):
                o = self.see(a, 'account3-single-preparation')
                self.assertEqual(o.state, 'dungeon_restart')
                self.assertEqual((o.facts['dungeon'], o.facts['repeat'], o.facts['single_battle']), ('death', None, True))

    def test_facility_menu_is_the_repeat_menu(self):
        self.assertEqual(self.see(3, 'account3-facility-menu').facts.get('menu'), 'repeat')


class Route(unittest.TestCase):
    def test_exploring_portal_takes_the_repeat_route(self):
        r = Recognizer(ROOT / 'profiles/account3.json')
        o = r.recognize(Image.open(FIX / 'account3-village-exploring-1.png').convert('RGB'))
        self.assertEqual(transition(worker(), o), ('select_battle_facility', {'dungeon_home'}))

    def test_single_preparation_is_cancelled_and_the_map_route_is_not_repeated(self):
        w = worker()
        single = obs('dungeon_restart', dungeon='death', difficulty='hard', repeat=None, single_battle=True)
        self.assertEqual(transition(w, single)[0], 'cancel_preparation')
        self.assertTrue(w.remote_ticket['single_prep'])
        listing = obs('dungeon_list', dungeon='death', hard_visible=True, hard_unlocked=True, hard_xy=[831, 480])
        self.assertEqual(transition(w, listing)[0], 'close_map_list')          # not choose_hard again
        self.assertEqual(transition(w, obs('dungeon_map'))[0], 'return_home_map')
        with self.assertRaisesRegex(ValueError, 'repeat_facility_not_found'):
            transition(w, obs('dungeon_home', menu='basic', facility_button=None))

    def test_a_found_facility_clears_the_flag_and_the_repeat_list_is_used(self):
        w = worker(); w.remote_ticket['single_prep'] = True
        self.assertEqual(transition(w, obs('dungeon_home', menu='basic', facility_button=[444, 255]))[0],
                         'select_battle_facility')
        self.assertNotIn('single_prep', w.remote_ticket)
        w.remote_ticket['single_prep'] = True
        self.assertEqual(transition(w, obs('dungeon_world'))[0], 'open_cairos')
        self.assertNotIn('single_prep', w.remote_ticket)
        listing = obs('dungeon_list', dungeon='death', hard_visible=True, hard_unlocked=True, hard_xy=[831, 480])
        self.assertEqual(transition(w, listing)[0], 'choose_hard')

    def test_first_offscreen_facility_still_tries_the_map(self):
        self.assertEqual(transition(worker(), obs('dungeon_home', menu='basic', facility_button=None)),
                         ('open_battle_map', {'dungeon_map'}))

    def test_reason_text_exists(self):
        from swmanager import reports
        text = Path(reports.__file__).read_text(encoding='utf8')
        self.assertIn("'repeat_facility_not_found'", text)


if __name__ == '__main__':
    unittest.main()
