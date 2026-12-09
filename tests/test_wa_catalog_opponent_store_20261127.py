"""2026-11-27 18:25 옥절: catalog-identified opponents (not in our roster) must reach the per-match store
that design-29 position identity reads, without overriding slots the base method already stored."""
import unittest
from types import SimpleNamespace

from rta_local import runner


def adapter_class():
    for v in vars(runner).values():
        if isinstance(v, type) and hasattr(v, 'remember_catalog_opponents'):
            return v
    raise AssertionError('no adapter with remember_catalog_opponents')


class Store(unittest.TestCase):
    def test_catalog_ids_are_stored_for_the_match(self):
        fn = adapter_class().remember_catalog_opponents
        a = SimpleNamespace(roster_match='m1', match_opponents={'m1': {'opponent:0': '13812', 'opponent:1': '18611'}})
        known = {'opponent:0': '13812', 'opponent:1': '18611', 'opponent:2': '16614', 'opponent:4': '21215'}
        self.assertEqual(fn(a, known), known)
        self.assertEqual(a.match_opponents['m1'], {'opponent:0': '13812', 'opponent:1': '18611',
                                                   'opponent:2': '16614', 'opponent:4': '21215'})

    def test_existing_slot_and_taken_monster_are_kept(self):
        fn = adapter_class().remember_catalog_opponents
        a = SimpleNamespace(roster_match='m1', match_opponents={'m1': {'opponent:0': '13812'}})
        fn(a, {'opponent:0': '99999', 'opponent:3': '13812'})
        self.assertEqual(a.match_opponents['m1'], {'opponent:0': '13812'})

    def test_no_match_key_stores_nothing(self):
        fn = adapter_class().remember_catalog_opponents
        a = SimpleNamespace(roster_match=None)
        fn(a, {'opponent:2': '16614'})
        self.assertFalse(getattr(a, 'match_opponents', {}))


if __name__ == '__main__':
    unittest.main()
