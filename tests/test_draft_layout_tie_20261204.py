"""2026-12-04 (옥절 487efdad 08:54, 7a5a76ef 09:18): second picker's first turn. One opponent portrait read as
'opponent:3' (unnamed) in the primary boxes and as 'opponent:0' (named) in the alternate boxes; the 1:1 tie kept
primary, so our first pick was decided with opponents=[] after the 3 s name wait. A tie now goes to the layout with
more named slots. Saved frames (data-runtime/world-arena-evidence) are replayed when kept."""
import glob
import json
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EV = ROOT / 'data-runtime/world-arena-evidence'


def adapter():
    from swmanager.skill_catalog import SkillPlanner
    from swmanager.world_arena import Controller
    from swmanager.world_arena_adapter import WorldScreenAdapter
    from swmanager.world_arena_live import WorldVision
    from swmanager.vision import Recognizer
    planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
    profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
    return WorldScreenAdapter('account2', Controller('account2', profile['favorites'], planner=planner),
                              WorldVision(ROOT / 'profiles', Recognizer(ROOT / 'profiles/account2.json').energy_bank),
                              profile, ROOT)


class SecondPickerFirstTurn(unittest.TestCase):
    def rows(self, match, n):
        from PIL import Image
        from swmanager import world_arena_adapter as A
        from swmanager.world_arena_screen import normalized
        found = glob.glob(str(EV / (match + '*') / (n + '.jpg')))
        if not found:
            self.skipTest('evidence not kept')
        ad = adapter(); ad._layout_probe = True
        im = normalized(Image.open(found[0]).convert('RGB'))
        return (ad.roster(im, A.OWN), ad.roster(im, A.OWN_ALTERNATE),
                ad.roster(im, A.OPP, True), ad.roster(im, A.OPP_ALTERNATE, True))

    def check(self, match, n, cid):
        from swmanager.world_arena_adapter import WorldScreenAdapter as A
        p, a, po, ao = self.rows(match, n)
        self.assertEqual(len(p) + len(po), len(a) + len(ao))           # the tie that kept primary before
        self.assertTrue(A.prefer_alternate(p, a, po, ao))
        self.assertEqual([r.get('monster_id') for r in ao], [cid])

    def test_seara_named_before_our_first_pick(self):
        self.check('487efdad', '0006', '15713')

    def test_vanessa_named_before_our_first_pick(self):
        self.check('7a5a76ef', '0005', '13812')


class Rule(unittest.TestCase):
    def test_counts_first_then_names(self):
        from swmanager.world_arena_adapter import WorldScreenAdapter as A
        r = lambda i, m=None: {'id': i, 'monster_id': m}
        self.assertTrue(A.prefer_alternate([], [r('a', 'a')], [], [r('o0')]))          # more slots
        self.assertFalse(A.prefer_alternate([r('a', 'a')], [], [r('o3')], [r('o0', 'x')]))  # more slots (primary)
        self.assertTrue(A.prefer_alternate([], [], [r('o3')], [r('o0', '15713')]))       # tie: named wins
        self.assertFalse(A.prefer_alternate([], [], [r('o0', 'x')], [r('o3')]))
        self.assertFalse(A.prefer_alternate([], [], [r('o0')], [r('o3')]))              # full tie: primary as before


if __name__ == '__main__':
    unittest.main()
