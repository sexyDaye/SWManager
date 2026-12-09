"""2026-11-26 account2 10th match: server sync-failure notice (void match) must be closed, never settled."""
import json
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from swmanager.world_arena import Controller


class SyncFailedNotice(unittest.TestCase):
    def setUp(self):
        self.c = Controller('account1', list('1234567890'))
        self.f = {'account': 'account1', 'verified': True, 'captured_at': 10, 'stage': 'lobby',
                  'mode': 'ranking', 'wings': 30, 'match_id': 'm'}
        a = self.c.plan(self.f, 10)
        self.c.acknowledge(a.token, True)

    def test_void_result_is_closed_without_settling(self):
        a = self.c.plan({**self.f, 'stage': 'result', 'stage_id': 'sync_failed', 'wings': None, 'result': 'void'}, 10)
        self.assertEqual(a.kind, 'close_result')
        self.assertEqual(self.c.budget.data['completed'], 0)
        self.assertIsNone(self.c.data.get('deferred_result'))

    def test_templates_registered(self):
        root = Path(__file__).resolve().parents[1] / 'profiles/templates/world_arena'
        spec = json.loads((root / 'notices.json').read_text(encoding='utf8'))
        for n in ('sync_failed_body', 'sync_failed_confirm'):
            self.assertIn(n, spec)
            t = np.asarray(Image.open(root / (n + '.png')))
            x, y, x2, y2 = spec[n]['roi']
            self.assertEqual(t.shape[:2], (y2 - y, x2 - x))


if __name__ == '__main__':
    unittest.main()
