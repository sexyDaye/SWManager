"""2026-11-21 19:04 account3: the village camera moved, the battle facility was off
screen, the initial dungeon entry waited 5 min -> remote_command_timeout. The bottom
'Battle' button -> world map -> 'Cairos Dungeon' reaches the same list (all accounts)."""
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager.dungeons import transition
from swmanager.vision import Recognizer

FIX = Path(__file__).parent / 'fixtures' / 'village-20261121'


def worker(action, phase='requested', initial=True):
    return SimpleNamespace(remote_ticket={'id': 'initial', 'action': action, 'phase': phase, 'initial': initial},
                           expected=None, hold_blocks_restart=lambda o: False)


class MapRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = Recognizer('profiles/account3.json')

    def see(self, name):
        return self.r.recognize(Image.open(FIX / name).convert('RGB'))

    def test_offscreen_facility_goes_through_the_battle_map(self):
        o = self.see('account3-facility-offscreen.png')
        self.assertEqual((o.state, o.facts.get('menu'), o.facts.get('facility_button')), ('dungeon_home', 'basic', None))
        self.assertEqual(transition(worker('dungeon:punisher'), o), ('open_battle_map', {'dungeon_map'}))
        m = self.see('account3-world-map.png')
        self.assertEqual(m.state, 'dungeon_map')
        self.assertEqual(transition(worker('dungeon:punisher'), m), ('open_map_cairos', {'dungeon_list'}))
        self.assertEqual(self.see('account3-map-cairos-list.png').state, 'dungeon_list')

    def test_visible_facility_keeps_the_repeat_route(self):
        o = self.r.recognize(Image.open(FIX / 'account1-vortex-1143.png').convert('RGB'))
        self.assertEqual(transition(worker('dungeon:steel'), o)[0], 'select_battle_facility')

    def test_returning_and_raid_still_go_home_from_the_map(self):
        m = self.see('account3-world-map.png')
        self.assertEqual(transition(worker('dungeon:steel', phase='returning'), m)[0], 'return_home_map')

    def test_energy_hold_returns_home_from_the_map(self):
        # 19:50 account3 (42 energy): list closed by the hold, map reopened Cairos -> loop.
        m = self.see('account3-world-map.png')
        w = worker('dungeon:punisher')
        w.remote_ticket['home_only'] = True
        self.assertEqual(transition(w, m)[0], 'return_home_map')
        w = worker('dungeon:punisher')
        w.hold_blocks_restart = lambda o: True
        self.assertEqual(transition(w, m)[0], 'return_home_map')

    def test_map_actions_exist_for_all_accounts(self):
        import json
        for a in (1, 2, 3):
            p = json.loads(Path(f'profiles/account{a}.json').read_text(encoding='utf8'))
            self.assertIn('open_battle_map', p['actions'])
            self.assertIn('open_map_cairos', p['actions'])


if __name__ == '__main__':
    unittest.main()


class CollapsedMenu(unittest.TestCase):
    """2026-11-27 18:11 account3: 'facility' menu (형상변환/정보/편집), facility off screen -> tap empty ground."""
    @classmethod
    def setUpClass(cls):
        cls.r = Recognizer('profiles/account3.json')
        cls.frame = Path(__file__).parent / 'fixtures' / 'village-20261127' / 'account3-collapsed-menu-1812.png'

    def test_collapsed_menu_taps_ground_instead_of_waiting(self):
        o = self.r.recognize(Image.open(self.frame).convert('RGB'))
        self.assertEqual((o.state, o.facts.get('menu'), o.facts.get('facility_button')), ('dungeon_home', 'facility', None))
        self.assertTrue(o.facts.get('deselect_xy'))
        self.assertEqual(transition(worker('dungeon:death'), o), ('deselect_village', {'dungeon_home'}))
        from swmanager.kairos_extra import route_point
        self.assertEqual(route_point('deselect_village', o.facts), o.facts['deselect_xy'])
