"""2026-11-26 19:37 옥절 446d2a61: an extra enemy target (arrow ~(150,123)) with no HP bar showed 4 % (3 px of
arrow-strip green) and was attacked as the finishing target 6 times while the 4 real enemies were 94-99 %.
With all 4 enemy slots confirmed, a bar-less enemy target in none of their columns is dropped (design 25 §10)."""
import json
import unittest
from pathlib import Path
from PIL import Image
from rta_local.status_effects import DebuffReader
from swmanager.world_arena_screen import ArrowTargets

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'qa-native/offslot-target-20261126'
PHANTOM = {'id': 'enemy:9', 'hp': 3 / 85, 'affinity': 'yellow', 'side': 'enemy', 'point': [150, 248], 'arrow': [150, 123]}


def arrows():
    prof = json.loads((ROOT / 'profiles/world-arena-account2.json').read_text(encoding='utf8'))
    return ArrowTargets(Image.open(ROOT / prof['arrow_reference']).convert('RGB'), prof['arrow_boxes'])


class OffSlotTargets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = arrows()

    def test_phantom_dropped_once_four_slots_are_known_real_enemies_kept(self):
        r = DebuffReader(); match = '446d2a61'
        frames = sorted(FIX.glob('okjeol-446d2a61-*.jpg'))
        for i, path in enumerate(frames):
            im = Image.open(path).convert('RGB')
            targets = self.a.describe(im, 'enemy') + [dict(PHANTOM)]
            out = r.read(im, targets, cache_key=(match, 'turn:%d' % i))
            ids = [u['id'] for u in out]
            real = [t['id'] for t in targets if t['id'] != 'enemy:9']
            for rid in real:
                self.assertIn(rid, ids, (path.name, rid))
            if i >= 3:                                   # 4 slots confirmed after 3 wide readings each
                self.assertNotIn('enemy:9', ids, path.name)
                self.assertTrue(all(u.get('hp', 1) > .9 for u in out if u.get('side') == 'enemy'), out)

    def test_unknown_slots_keep_every_target(self):
        r = DebuffReader()
        im = Image.open(FIX / 'okjeol-446d2a61-0024.jpg').convert('RGB')
        out = r.read(im, self.a.describe(im, 'enemy') + [dict(PHANTOM)], cache_key=('m', 'turn:1'))
        self.assertIn('enemy:9', [u['id'] for u in out])     # first frame: nothing confirmed yet
        out = r.read(im, [dict(PHANTOM)], cache_key=None)    # opponent turn / no scope
        self.assertIn('enemy:9', [u['id'] for u in out])

    def test_column_rule_keeps_a_knocked_down_enemy(self):
        r = DebuffReader()
        r._bar_memo = ('m', [{'x': x, 'y': y, 'hits': 5} for x, y in ((277, 110), (445, 69), (601, 109), (758, 103))])
        moved = {'id': 'enemy:2', 'side': 'enemy', 'arrow': [777, 139], 'point': [777, 264]}
        edge = {'id': 'enemy:4', 'side': 'enemy', 'arrow': [899, 110], 'point': [899, 235]}
        self.assertFalse(r._off_slot(moved, ('m', 1)))       # 61 px below its slot, same column
        self.assertTrue(r._off_slot(edge, ('m', 1)))         # wing effect at the right edge
        self.assertTrue(r._off_slot(dict(PHANTOM), ('m', 1)))
        self.assertFalse(r._off_slot(dict(PHANTOM), ('other', 1)))
        self.assertFalse(r._off_slot({'id': 'enemy:5', 'side': 'enemy'}, ('m', 1)))
        self.assertFalse(r._off_slot(dict(PHANTOM), None))

    def test_failure_keeps_the_target(self):
        r = DebuffReader(); r._bar_memo = ('m', None)
        self.assertFalse(r._off_slot(dict(PHANTOM), ('m', 1)))


if __name__ == '__main__':
    unittest.main()
