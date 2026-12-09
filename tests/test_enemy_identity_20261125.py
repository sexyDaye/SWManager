"""2026-11-25: battle enemies have no monster id; element affinity names them when unique."""
import unittest

from rta_local.enemy_identity import EnemyIdentities, allowed

EL = {'16811': 'Water', '25313': 'Wind', '13812': 'Fire', '20714': 'Light', '35913': 'Wind'}


class Affinity(unittest.TestCase):
    def test_affinity_semantics(self):
        self.assertEqual(allowed('Fire', 'green'), {'Wind'})
        self.assertEqual(allowed('Fire', 'red'), {'Water'})
        self.assertEqual(allowed('Fire', 'yellow'), {'Fire', 'Light', 'Dark'})
        self.assertEqual(allowed('Light', 'green'), {'Dark'})
        self.assertIsNone(allowed('Fire', 'unknown'))

    def test_unique_element_and_elimination(self):
        ids = EnemyIdentities(EL.get); ids.reset('m', ['16811', '25313', '13812', '20714'])
        enemies = [{'uid': 'a', 'affinity': 'red'}, {'uid': 'b', 'affinity': 'green'},
                   {'uid': 'c', 'affinity': 'yellow'}, {'uid': 'd', 'affinity': 'yellow'}]
        ids.observe('13812', enemies)                       # Fire actor
        self.assertEqual(ids.identity('a'), '16811')        # red vs Fire = Water
        self.assertEqual(ids.identity('b'), '25313')        # green vs Fire = Wind
        self.assertIsNone(ids.identity('c'))                # Fire or Light: two candidates left
        ids.observe('16811', [{'uid': 'c', 'affinity': 'red'}, {'uid': 'd', 'affinity': 'yellow'}])  # Water actor
        self.assertEqual(ids.identity('d'), '20714')        # neutral to Water and not Fire -> Light
        self.assertEqual(ids.identity('c'), '13812')

    def test_same_element_stays_unknown(self):
        ids = EnemyIdentities(EL.get); ids.reset('m', ['25313', '35913'])
        ids.observe('13812', [{'uid': 'x', 'affinity': 'green'}])
        self.assertIsNone(ids.identity('x'))                # two Wind opponents


if __name__ == '__main__':
    unittest.main()
