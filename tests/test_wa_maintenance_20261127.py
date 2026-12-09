"""2026-11-27 17:11 옥절: after the 17:01 client update the World/Dimension Arena cards showed '점검 중'.

The badge covered the World emblem, the chooser was unknown and the WA entry paused as
world_arena_entry_unacknowledged. Now the chooser is recognized (normal Arena still usable),
the WA request ends without a pause and the back arrow returns to the world map.
Frames: qa-native/wa-maintenance-20261127 (account2), qa-native/dimension-arena-20261113 (normal chooser).
"""
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from rta_local.entry import LobbyEntry, SIZE
from swmanager.arena import ArenaVision

ROOT = Path(__file__).resolve().parents[1]
MAINT = ROOT / 'qa-native/wa-maintenance-20261127/account2-choice-maintenance-1712.png'
NORMAL = ROOT / 'qa-native/dimension-arena-20261113/02-after-arena-tap.png'
MAP = ROOT / 'qa-native/wa-maintenance-20261127/account2-world-map-1715.png'


def frame(path):
    return Image.open(path).convert('RGB')


def norm(image):
    return image.resize(SIZE, Image.Resampling.LANCZOS)


class Vision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not MAINT.exists() or not NORMAL.exists():
            raise unittest.SkipTest('captured frames are required')
        cls.v = ArenaVision(ROOT / 'profiles', {})

    def facts(self, path):
        return self.v.facts(None, normalized=norm(frame(path)), entry_only=True)

    def test_maintenance_chooser_is_known_and_flagged(self):
        f = self.facts(MAINT)
        self.assertEqual(f.get('state'), 'arena_choice')
        self.assertTrue(f.get('world_maintenance'))
        self.assertEqual(f.get('arena_action'), 'arena_choose')  # normal Arena card still chosen by management

    def test_normal_chooser_is_not_maintenance(self):
        f = self.facts(NORMAL)
        self.assertEqual(f.get('state'), 'arena_choice')
        self.assertFalse(f.get('world_maintenance'))

    def test_world_map_is_not_a_chooser(self):
        self.assertNotEqual(self.facts(MAP).get('state'), 'arena_choice')


class Entry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not MAINT.exists():
            raise unittest.SkipTest('captured frames are required')
        cls.v = ArenaVision(ROOT / 'profiles', {})

    def make(self, image):
        e = LobbyEntry.__new__(LobbyEntry)
        e.spec = {}
        e.templates = {}
        taps = []
        o = SimpleNamespace(state='unknown', evidence={}, facts={})
        arena = SimpleNamespace(facts=lambda img, normalized=None, navigation_only=False, entry_only=False:
                                {} if navigation_only else self.v.facts(img, normalized=normalized, entry_only=entry_only))
        e.w = SimpleNamespace(
            id='account2', rec=SimpleNamespace(recognize=lambda img: o, profile={'actions': {}},
                                               navigation=SimpleNamespace(facts=lambda *a, **k: None), arena=arena),
            device=SimpleNamespace(capture=lambda: image, tap=taps.append),
            history=[], pause=lambda reason: taps.append(('PAUSE', reason)))
        return e, taps

    def test_route_is_maintenance_back(self):
        e, _ = self.make(frame(MAINT))
        r = e.describe(frame(MAINT))
        self.assertEqual((r['action'], r['xy']), ('rta_world_maintenance', [950, 514]))

    def test_request_ends_without_pause_and_taps_back_once(self):
        image = frame(MAINT)
        e, taps = self.make(image)
        saved = []
        task = {'start_requested': {'at': 0, 'batch': 30}, 'enabled': True,
                'entry_pending': {'stage': 'arena_world', 'action': 'rta_open_building', 'xy': [1, 2], 'sent_at': 0}}
        cycle = SimpleNamespace(task=task, save=lambda: saved.append(dict(task)), stopped=lambda: False,
                                can_service_dungeon=lambda: False)
        e.w.dimension_cycle = None
        self.assertTrue(e.tick(cycle, image))
        self.assertEqual(task['phase'], 'request_complete')
        self.assertTrue(task['no_more_matches'])
        self.assertFalse(task['enabled'])
        self.assertNotIn('start_requested', task)
        self.assertIn('점검', task['start_error'])
        self.assertFalse(any(isinstance(t, tuple) and t and t[0] == 'PAUSE' for t in taps))
        x, y = taps[-1]
        self.assertEqual((round(x), round(y)), (round(950 * image.size[0] / SIZE[0]), round(514 * image.size[1] / SIZE[1])))
        self.assertEqual(len(taps), 1)


if __name__ == '__main__':
    unittest.main()


class DimensionArenaMaintenance(unittest.TestCase):
    """The same '점검 중' badge covers the Dimension Arena card; a request ends without the 15-min stall pause."""
    @classmethod
    def setUpClass(cls):
        if not MAINT.exists() or not NORMAL.exists():
            raise unittest.SkipTest('captured frames are required')
        from swmanager.vision import Recognizer
        cls.r = Recognizer(ROOT / 'profiles/account2.json')

    def see(self, path):
        self.r.darena.enabled = True
        try:
            return self.r.recognize(frame(path))
        finally:
            self.r.darena.enabled = False

    def test_badge_flags_the_dimension_chooser(self):
        o = self.see(MAINT)
        self.assertEqual((o.state, o.facts.get('maintenance')), ('darena_choice', True))
        o = self.see(NORMAL)
        self.assertEqual((o.state, o.facts.get('maintenance')), ('darena_choice', False))

    def test_request_ends_with_back_not_card(self):
        from swmanager.dimension_arena import DimensionArenaCycle
        c = DimensionArenaCycle.__new__(DimensionArenaCycle)
        taps, done = [], []
        c.last_input, c.last_state = -1e9, None
        c.task = {'id': 'x', 'enabled': True}
        c.callback = None
        c.save = lambda: None
        c.w = SimpleNamespace(id='account2', name='2번 계정', expected=None,
                              arena_cycle=SimpleNamespace(tap=lambda o, name, xy, now: taps.append((name, xy)) or True))
        c.finish = lambda status, detail: done.append((status, detail))
        o = SimpleNamespace(state='darena_choice', facts={'maintenance': True})
        self.assertTrue(c.end_for_maintenance(o, 100.0))
        self.assertEqual(taps, [('darena_maintenance_back', [950, 514])])
        self.assertEqual(done[0][0], 'failed')
        self.assertIn('점검', done[0][1])
