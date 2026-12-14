"""2026-12-14 15:23~15:50 다에(account1): the red-energy Inferas batch ran 20 times while the card said '번개 회복 대기'
(the yellow energy hold stays set during the batch). A running dimension batch is shown instead."""
import time
import unittest

from swmanager.reports import account_summary, readable_summary


def status(state, dimension=True, **extra):
    now = time.time()
    s = {'id': 'account1', 'state': state, 'last_seen': now, 'energy': 6, 'energy_updated': now, 'energy_hold': True,
         'dungeon': 'death', 'dimension': {'enabled': dimension, 'regions': ['inferath'], 'index': 0, 'count': 12,
                                           'phase': 'run', 'red_energy': 60, 'energy_updated': now}}
    s.update(extra)
    return s


class DimensionOverHold(unittest.TestCase):
    def test_running_batch_and_village_peek_show_the_batch(self):
        for state in ('dimension_running', 'dungeon_home'):
            for s in (status(state), status(state, energy_hold=False, dungeon_energy_wait=True)):
                c = readable_summary(s)
                self.assertNotIn('번개 회복 대기', c['headline'] + c['badge'], state)
                self.assertIn('12 / 30', c['headline'], state)
                self.assertNotIn('번개 회복 대기', account_summary(s)['progress'], state)

    def test_hold_without_a_batch_still_shows_the_wait(self):
        c = readable_summary(status('dungeon_home', dimension=False))
        self.assertEqual(c['headline'], '번개 회복 대기')

    def test_drop_info_inspection_is_not_a_batch(self):
        s = status('dungeon_home')
        s['dimension']['inspect_only'] = True
        self.assertNotIn('12 / 30', readable_summary(s)['headline'])


if __name__ == '__main__':
    unittest.main()
