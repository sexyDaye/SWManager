import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from unittest.mock import patch
from swmanager.vision import Recognizer, action_coordinates
import test_safety


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.image = Image.new('RGB', (100, 50), 'gray')
        self.image.paste('red', (5, 5, 35, 25))
        self.image.paste('blue', (45, 5, 75, 25))
        signals = {}
        for name, roi in [('a', [10, 10, 30, 20]), ('b', [50, 10, 70, 20])]:
            self.image.crop(roi).save(self.base / f'{name}.png')
            signals[name] = {'roi': roi, 'template': f'{name}.png', 'value': '30'}
        self.profile = {'size': [100, 50], 'auto_scale_resolution': True,
                        'signals': signals, 'states': {'finished': {
                            'all': ['a', 'b'], 'facts': {'count': 'a', 'total': 'b'}}},
                        'actions': {'open_sell': [70, 35]}}

    def recognizer(self):
        path = self.base / 'profile.json'
        path.write_text(json.dumps(self.profile), encoding='utf-8')
        return Recognizer(path)

    def test_upscale_and_downscale_preserve_state_and_facts(self):
        rec = self.recognizer()
        for size in ((50, 25), (100, 50), (200, 100), (300, 150)):
            result = rec.recognize(self.image.resize(size))
            self.assertEqual(result.state, 'finished')
            self.assertEqual(result.facts, {'count': '30', 'total': '30'})
            self.assertEqual(result.evidence['resolution'], list(size))

    def test_aspect_change_and_rotation_do_not_recognize_or_click(self):
        rec = self.recognizer()
        for size in ((100, 75), (50, 100)):
            self.assertEqual(rec.recognize(self.image.resize(size)).state, 'unknown')
            with self.assertRaisesRegex(ValueError, 'aspect_ratio_changed'):
                action_coordinates(self.profile, 'open_sell', size)

    def test_strict_profile_retains_original_behavior(self):
        self.profile['auto_scale_resolution'] = False
        self.assertEqual(self.recognizer().recognize(self.image.resize((200, 100))).state, 'unknown')

    def test_coordinates_scale_and_edge_remains_inside_screen(self):
        self.assertEqual(action_coordinates(self.profile, 'open_sell', (200, 100)), [140, 70])
        self.profile['actions']['edge'] = [99, 49]
        self.assertEqual(action_coordinates(self.profile, 'edge', (50, 25)), [49, 24])

    def test_tiny_offset_scales_and_stays_within_screen(self):
        with patch('swmanager.vision.random.randint', side_effect=[-2, 2]):
            self.assertEqual(action_coordinates(self.profile, 'open_sell', (200, 100), 2), [136, 74])
        self.profile['actions']['corner'] = [0, 49]
        with patch('swmanager.vision.random.randint', side_effect=[-2, 2]):
            self.assertEqual(action_coordinates(self.profile, 'corner', (200, 100), 2), [0, 98])
        for invalid in (3, -1, True, 1.5):
            with self.assertRaises(ValueError):
                action_coordinates(self.profile, 'open_sell', (100, 50), invalid)

    def test_worker_uses_resolution_from_fresh_capture(self):
        fixture = test_safety.SafetyTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.w.rec = self.recognizer()
        frames = iter([self.image.resize((200, 100)), self.image.resize((300, 150))])
        fixture.adb.capture = lambda: next(frames)
        fixture.w.streak = 1
        fixture.w.last_signature = json.dumps(['finished', {'count': '30', 'total': '30'}], sort_keys=True)
        fixture.w.tick(0)
        self.assertEqual(fixture.adb.taps, [[210, 105]])


if __name__ == '__main__':
    unittest.main()
