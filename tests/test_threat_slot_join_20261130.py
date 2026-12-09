"""2026-11-30 17:50: enemies without a uid on one frame collided on the key None in the threat publisher, so every
uid-less target took the last one's monster (희옥 17:43: three enemies named 베르데하일). Joined by slot id now."""
import tempfile
import unittest
from pathlib import Path

from swmanager.wa_threat_live import ThreatPublisher

CIDS = ['14712', '15715', '32814', '25011']


class SlotJoin(unittest.TestCase):
    def test_uidless_enemies_keep_their_own_monster(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'data-runtime').mkdir()
            p = ThreatPublisher('account3', Path(d))
            targets = [{'side': 'enemy', 'id': 'enemy:%d' % i, 'uid': None, 'hp': .9, 'point': [300 + 150 * i, 175]}
                       for i in range(4)]
            enemies = [{'id': 'enemy:%d' % i, 'uid': None, 'hp': .9, 'com2us_id': c} for i, c in enumerate(CIDS)]
            p.update('m1', 3, None, targets, enemies, [])
            self.assertEqual([r['com2us_id'] for r in p.last_rows], CIDS)


if __name__ == '__main__':
    unittest.main()
