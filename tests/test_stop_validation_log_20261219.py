"""2026-12-19 옥절 11:25: a queued World Arena start vanished; stop_validation now logs its caller."""
import types
import unittest

from swmanager.world_arena_live import WorldCycle as WorldArenaCycle


def fake(task):
    c = types.SimpleNamespace(task=task, runtime=None, w=types.SimpleNamespace(id='account2'))
    c.retire_interrupted_match = lambda: False
    c.save = lambda: None
    return c


def stopper(cycle):
    return WorldArenaCycle.stop_validation(cycle)


class StopValidationLog(unittest.TestCase):
    def test_pending_start_logs_caller(self):
        cycle = fake({'start_requested': {'batch': 30}, 'enabled': False})
        with self.assertLogs('swmanager', 'INFO') as logs:
            stopper(cycle)
        line = '\n'.join(logs.output)
        self.assertIn('stop_validation (start_requested=True', line)
        self.assertIn('stopper', line)
        self.assertNotIn('start_requested', cycle.task)
        self.assertEqual(cycle.task['phase'], 'stopped')

    def test_already_stopped_is_quiet(self):
        cycle = fake({'enabled': True, 'no_more_matches': True})
        with self.assertNoLogs('swmanager', 'INFO'):
            stopper(cycle)


if __name__ == '__main__':
    unittest.main()
