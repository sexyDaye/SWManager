"""2026-11-30: kit counter (라간 s3 on cooldown, 라이카 passive) moves the enemy one class later; 손행자 (counters for other
allies) and 조세핀/엘레노어 (timed counter with a buff icon) are not affected."""
import unittest
from types import SimpleNamespace
from rta_local import policy


def unit(cid, hp=1.0):
    return SimpleNamespace(id='e' + cid, uid='u' + cid, com2us_id=cid, hp=hp, buffs=[], debuffs=[], status_turns=None, alive=True, selectable=True, affinity='unknown', role=None)


class KitCounter(unittest.TestCase):
    def test_classification(self):
        self.assertTrue(policy.kit_counter('14612'))
        self.assertTrue(policy.kit_counter('16612'))
        self.assertFalse(policy.kit_counter('16813'))
        self.assertFalse(policy.kit_counter('21811'))
        self.assertFalse(policy.kit_counter('21514'))

    def test_counter_kit_is_one_class_lower(self):
        u = unit('14612')
        base = policy.priority_rank(u)
        policy._KIT_COUNTER['14612'] = False
        try:
            self.assertEqual(policy.priority_rank(u), base + 1 if base < policy.TOP_CLASS else base)
        finally:
            policy._KIT_COUNTER.pop('14612', None)

    def test_finishable_counter_kit_still_finished(self):
        ranked = policy.kill_order([unit('14612', hp=.1), unit('16813')])
        self.assertEqual(ranked[0].com2us_id, '14612')


if __name__ == '__main__':
    unittest.main()
