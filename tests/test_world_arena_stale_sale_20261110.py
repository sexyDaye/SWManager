"""2026-11-10 00:00 account1: World Arena 30 was rejected ('입장 이동 중단') because a
23:29 rune sale stayed 'uncertain' after its reward screen had been left."""
import unittest
import test_safety as fixture


class StaleSaleTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.store = self.w.store

    def op(self, kind, status='uncertain'):
        oid = self.store.begin(self.w.id, kind, 'p', cost=90 if kind == 'purchase' else 0, max_count=5, max_cost=900)
        self.store.finish(oid, status)
        return oid

    def test_stale_sale_is_retained_as_unverified_and_entry_is_allowed(self):
        oid = self.op('sale')
        self.w.operation = oid
        self.assertTrue(self.w.retire_stale_sale_for_entry())
        self.assertEqual(self.store.unresolved(self.w.id), [])
        self.assertIsNone(self.w.operation)
        row = self.store.db.execute('SELECT status FROM operations WHERE id=?', (oid,)).fetchone()
        self.assertEqual(row[0], 'unverified')

    def test_uncertain_purchase_still_blocks(self):
        self.op('purchase')
        self.assertFalse(self.w.retire_stale_sale_for_entry())
        self.assertEqual(len(self.store.unresolved(self.w.id)), 1)

    def test_nothing_to_retire(self):
        self.assertFalse(self.w.retire_stale_sale_for_entry())


class StaleSaleOnRequestTests(unittest.TestCase):
    """12:30 account1: after a reboot '아레나 날개소모 후 던전 복귀' was refused for the 23:29 sale."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.store = self.w.store
        oid = self.store.begin(self.w.id, 'sale', 'p'); self.store.finish(oid, 'uncertain')

    def test_village_screen_retires_the_sale(self):
        from swmanager.vision import Observation
        self.f.rec.observation = Observation('dungeon_home', {'menu': 'basic'}, {})
        self.assertTrue(self.w.retire_stale_sale_on_request())
        self.assertEqual(self.store.unresolved(self.w.id), [])

    def test_reward_screen_keeps_the_sale_for_normal_reconciliation(self):
        from swmanager.vision import Observation
        for state in ('finished', 'sold', 'sell_confirm'):
            self.f.rec.observation = Observation(state, {}, {})
            self.assertFalse(self.w.retire_stale_sale_on_request())
        self.assertEqual(len(self.store.unresolved(self.w.id)), 1)


class InterruptedMatchTests(unittest.TestCase):
    """12:30 account2: the 00:10 match cut off by the PC shutdown kept World Arena 'in flight'."""
    def cycle(self, age, action=True):
        import os, tempfile, time
        from types import SimpleNamespace
        from unittest.mock import Mock
        from pathlib import Path
        from swmanager.world_arena_live import WorldCycle
        root = tempfile.mkdtemp(); self.addCleanup(__import__('shutil').rmtree, root, True)
        folder = Path(root) / 'world-arena-evidence' / 'm1'; folder.mkdir(parents=True)
        (folder / '0001.json').write_text('{}'); stamp = time.time() - age
        os.utime(folder / '0001.json', (stamp, stamp))
        controller = SimpleNamespace(budget=SimpleNamespace(data={'pending': {'id': 'm1', 'before': 30}}),
                                     data={'deferred_result': None,
                                           'pending_action': {'kind': 'queue', 'token': 'm1:queue'} if action else None})
        c = SimpleNamespace(runtime=SimpleNamespace(controller=controller, pending=None), task={}, save=Mock(),
                            w=SimpleNamespace(id='account2', cfg={'data_dir': root}),
                            INTERRUPTED_MATCH_SECONDS=WorldCycle.INTERRUPTED_MATCH_SECONDS)
        return c, controller

    def test_old_interrupted_match_is_retired_uncounted(self):
        from swmanager.world_arena_live import WorldCycle
        c, controller = self.cycle(12 * 3600)
        self.assertTrue(WorldCycle.retire_interrupted_match(c))
        self.assertIsNone(controller.budget.data['pending'])
        self.assertIsNone(controller.data['pending_action'])
        self.assertEqual(c.task['abandoned_matches'][0]['reason'], 'interrupted_result_not_observed')

    def test_a_match_with_recent_evidence_is_kept(self):
        from swmanager.world_arena_live import WorldCycle
        c, controller = self.cycle(60)
        self.assertFalse(WorldCycle.retire_interrupted_match(c))
        self.assertIsNotNone(controller.budget.data['pending'])


if __name__ == '__main__':
    unittest.main()
