"""2026-11-20 account1 (all accounts): a finished Trial task (11-15) stayed enabled
with stop_requested and mode=None; normal management walked back into the Tower
and crashed on the mode screen (TypeError)."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from swmanager.tower import TowerCycle


def worker(account, task):
    flags = {(account, 'tower_task'): task}
    store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), v) if v is not None else flags.get((a, n)))
    return SimpleNamespace(id=account, store=store), flags


class StaleTowerTask(unittest.TestCase):
    STALE = {'enabled': True, 'target': 'both', 'mode': None, 'phase': 'result', 'inflight': True, 'stop_requested': True}

    def test_stopped_task_without_requester_is_cancelled_at_startup_all_accounts(self):
        for account in ('account1', 'account2', 'account3'):
            w, flags = worker(account, dict(self.STALE))
            cycle = TowerCycle(w)
            self.assertFalse(cycle.active)
            self.assertEqual(flags[(account, 'tower_task')]['phase'], 'cancelled')

    def test_running_task_is_kept(self):
        w, _ = worker('account1', {'enabled': True, 'target': 'hard', 'mode': 'hard', 'phase': 'enter'})
        self.assertTrue(TowerCycle(w).active)

    def test_mode_screen_never_chooses_for_a_stopped_or_modeless_task(self):
        for task in ({'enabled': True, 'mode': None, 'phase': 'enter'},
                     {'enabled': True, 'mode': 'hard', 'phase': 'enter', 'stop_requested': True}):
            w, _ = worker('account1', {'enabled': False})
            cycle = TowerCycle(w); cycle.task = dict(task); cycle.tap = Mock(return_value=True)
            w.paused = w.emergency = w.stop = SimpleNamespace(is_set=lambda: False)
            w.activity = SimpleNamespace(active=False); w.operation = None; w.store.unresolved = lambda a: []
            w.arena_cycle = SimpleNamespace(phase=None, request=None); w.remote_ticket = None
            o = SimpleNamespace(state='tower_modes', facts={})
            cycle.tick(o, 100.0)
            self.assertEqual(cycle.tap.call_args[0][1], 'tower_close_map')


if __name__ == '__main__':
    unittest.main()
