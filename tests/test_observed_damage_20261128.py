"""2026-11-28: live damage attribution -> threat bonus (rta_local/threat.py observed_bonus, wa_threat_live._attribute)."""
import tempfile
import unittest

from rta_local import threat
from swmanager.wa_threat_live import ThreatPublisher

U = 'account2:m1:enemy:%d'


class ObservedDamage(unittest.TestCase):
    def setUp(self):
        threat.OBSERVED.clear()

    def tearDown(self):
        threat.OBSERVED.clear()

    def test_bonus_needs_loss_and_ramps(self):
        threat.note_observed('m1', {U % 1: 0.2, U % 2: 0.05}, 0.25)
        self.assertEqual(threat.observed_bonus(U % 1), 0.0)                 # < 0.3 attributed: no evidence yet
        threat.note_observed('m1', {U % 1: 0.9, U % 2: 0.3}, 1.2)
        self.assertEqual(threat.observed_bonus(U % 1), 30.0)                # 75% share -> 40, capped 30
        self.assertEqual(threat.observed_bonus(U % 2), 0.0)                 # 25% = even share -> nothing
        self.assertEqual(threat.observed_bonus('account2:m2:enemy:1'), 0.0)

    def test_threat_includes_bonus(self):
        st = threat.EnemyState(U % 1, None)
        before = threat.threat(st)
        threat.note_observed('m1', {U % 1: 0.5, U % 2: 0.5}, 1.0)
        self.assertAlmostEqual(threat.threat(st) - before, 20.0, places=2)  # 50% share x 80 = 20

    def test_registry_is_bounded_and_replaced_per_match(self):
        for i in range(threat.OBSERVED_MAX + 50):
            threat.note_observed('x%d' % i, {'a:x%d:enemy:1' % i: 1.0}, 1.0)
        self.assertLessEqual(len(threat.OBSERVED), threat.OBSERVED_MAX)
        threat.note_observed('m1', {U % 1: 1.0}, 1.0)
        threat.note_observed('m1', {U % 2: 1.0}, 1.0)
        self.assertNotIn(U % 1, threat.OBSERVED)

    def test_publisher_attributes_loss_to_casters_with_one_late_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            p = ThreatPublisher('account2', d)
            p._attribute('m1', [{'kind': 'ally_hp_loss', 'total': 0.4}])                      # banner not read yet
            p._attribute('m1', [{'kind': 'ally_hp_loss', 'total': 0.2},
                                {'kind': 'enemy_skill_seen', 'uid': U % 3}])                    # late banner
            self.assertAlmostEqual(threat.OBSERVED[U % 3]['dealt'], 0.6)
            p._attribute('m1', [{'kind': 'ally_hp_loss', 'total': 0.4},
                                {'kind': 'enemy_skill_seen', 'uid': U % 3},
                                {'kind': 'enemy_skill_inferred', 'uid': U % 4}])
            self.assertAlmostEqual(threat.OBSERVED[U % 3]['dealt'], 0.8)
            self.assertAlmostEqual(threat.OBSERVED[U % 4]['total'], 1.0)
            p._attribute('m2', [{'kind': 'enemy_skill_seen', 'uid': 'account2:m2:enemy:1'}])  # new match resets
            self.assertEqual(p.observed['match'], 'm2')


if __name__ == '__main__':
    unittest.main()


class TurnPendingEvidence(unittest.TestCase):
    def test_one_frame_per_turn_after_skill_and_delay(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from PIL import Image
        from swmanager import world_arena_adapter as wa, world_arena_live as live
        obj = SimpleNamespace(account='account2', root=__import__('pathlib').Path('.'), own_turn=True, turn_number=5,
                              controller=SimpleNamespace(data={'selection': {'token': 'm1:turn:5', 'skill_id': 1}}))
        pil = Image.new('RGB', (10, 10))
        calls = []
        with patch.object(live.FRAME_POOL, 'submit', lambda *a: calls.append(a)), \
                patch.object(wa.time, 'monotonic', side_effect=[100.0, 100.3, 101.0, 101.5]):
            for _ in range(4):
                wa.WorldScreenAdapter.note_turn_pending(obj, pil, 'm1', {'verified': False, 'reason': 'actor_icons_unverified'})
        self.assertEqual(len(calls), 1)                                   # 1st arms, 2nd < 0.8 s, 3rd saves, 4th same turn
        self.assertEqual(calls[0][3]['panel']['reason'], 'actor_icons_unverified')
        obj.controller.data['selection'] = {'token': 'm1:turn:4'}         # no skill chosen this turn -> nothing
        with patch.object(live.FRAME_POOL, 'submit', lambda *a: calls.append(a)):
            wa.WorldScreenAdapter.note_turn_pending(obj, pil, 'm1', {})
        self.assertEqual(len(calls), 1)
