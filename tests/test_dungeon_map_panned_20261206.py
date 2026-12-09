"""2026-12-06 19:56 account1 (다에): a world map panned 314 px left was unknown -> unknown_screen_persisted pause.
A panned map is dungeon_map when both labels keep their usual spacing; the Cairos tap moves with the map."""
import types
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FRAME = ROOT / 'qa-native' / 'dungeon-map-panned-20261206' / 'account1-map-panned-1956.png'


def worker(action, **ticket):
    return types.SimpleNamespace(remote_ticket={'action': action, 'phase': 'requested', **ticket},
                                 hold_blocks_restart=lambda o: False)


class PannedMap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.vision import Recognizer
        cls.image = Image.open(FRAME).convert('RGB')
        cls.obs = {a: Recognizer(f'profiles/{a}.json').recognize(cls.image) for a in ('account1', 'account2', 'account3')}

    def test_all_accounts_recognise_the_panned_map(self):
        for account, o in self.obs.items():
            self.assertEqual(o.state, 'dungeon_map', account)
            self.assertEqual(o.facts.get('map_shift'), [-314, 0], account)
            self.assertEqual(o.facts.get('cairos_xy'), [236, 483], account)

    def test_cairos_tap_follows_the_shift(self):
        from swmanager.kairos_extra import route_point
        self.assertEqual(route_point('open_map_cairos', self.obs['account1'].facts), [236, 483])
        self.assertIsNone(route_point('open_map_cairos', {}))  # unpanned map keeps the profile point

    def test_route(self):
        from swmanager.dungeons import transition
        from swmanager.vision import Observation
        o = self.obs['account1']
        self.assertEqual(transition(worker('dungeon:death'), o), ('open_map_cairos', {'dungeon_list'}))
        off = Observation('dungeon_map', {'map_shift': [-700, 0]}, {})
        self.assertEqual(transition(worker('dungeon:death'), off), ('return_home_map', {'dungeon_home'}))

    def test_unrelated_screens_stay_unknown_or_other(self):
        # The village (no map back button) never becomes dungeon_map.
        from swmanager.vision import Recognizer
        village = Image.open(ROOT / 'qa-native/arena-settlement-20261020/idle-second-frame.png').convert('RGB')
        self.assertNotEqual(Recognizer('profiles/account1.json').recognize(village).state, 'dungeon_map')


class ExploredFacility(unittest.TestCase):
    """19:20~ account1: exploration finished lit the facility's rune stones; the plain body scored .908 (< .94),
    facility_button None -> map route -> single-battle prep -> panned map. Variant facility_body_explored_20261206."""

    def test_village_finds_the_facility(self):
        from swmanager.vision import Recognizer
        image = Image.open(ROOT / 'qa-native/dungeon-map-panned-20261206/account1-village-explored-1937.png').convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            o = Recognizer(f'profiles/{account}.json').recognize(image)
            self.assertEqual(o.state, 'dungeon_home', account)
            self.assertEqual(o.facts.get('facility_button'), [653, 428], account)


if __name__ == '__main__':
    unittest.main()
