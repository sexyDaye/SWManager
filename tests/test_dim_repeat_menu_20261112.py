"""2026-11-12 account3: a plain village with a dimmed repeat menu went 'unknown'
and paused the account (unknown_screen_persisted). A popup over the same menu
must stay unrecognised."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.dungeons import Navigation

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / 'qa-native/dim-repeat-20261112'


class DimRepeatMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DIR.exists():
            raise unittest.SkipTest('captured frames are required')
        cls.nav = Navigation(ROOT / 'profiles')

    def facts(self, name):
        return self.nav.facts(Image.open(DIR / name).convert('RGB'))

    def test_dimmed_village_is_home_with_repeat_menu(self):
        for name in ('account3-dim.png', 'account1-dim.png'):
            facts = self.facts(name)
            self.assertEqual((facts.get('state'), facts.get('menu')), ('dungeon_home', 'repeat'), name)

    def test_popup_over_the_menu_is_not_home(self):
        self.assertNotEqual(self.facts('dimension-popup.png').get('state'), 'dungeon_home')


if __name__ == '__main__':
    unittest.main()


class NewCompleteBadge(unittest.TestCase):
    """The 2026-11-12 game update's COMPLETE badge on the village (account1)."""
    def test_live_complete_badge_is_found(self):
        path = ROOT / 'qa-native/exploration-complete-20261112/account1-home-complete.png'
        if not path.exists():
            self.skipTest('captured frame is required')
        from swmanager.vision import Recognizer
        r = Recognizer(ROOT / 'profiles/account1.json')
        im = Image.open(path).convert('RGB').resize((1000, 562), Image.Resampling.LANCZOS)
        self.assertEqual(r.arena.locate_complete(im), [624, 357])


class FadedRepeatButtons(unittest.TestCase):
    """2026-11-13 09:21 account2: a building drawn over '연속전투/탐색전투' made
    them half-transparent; the opaque '차원이동' label identifies the menu."""
    def test_faded_buttons_village_is_home(self):
        path = DIR / 'account2-faded.png'
        if not path.exists():
            self.skipTest('captured frame is required')
        facts = Navigation(ROOT / 'profiles').facts(Image.open(path).convert('RGB'))
        self.assertEqual((facts.get('state'), facts.get('menu')), ('dungeon_home', 'repeat'))
