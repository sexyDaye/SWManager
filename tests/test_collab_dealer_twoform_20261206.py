"""2026-12-06 옥절 18:21·18:29: 자료 없는 딜러(물 프리렌·빛 이안) 과소평가, 2형태(쌍둥이천사) 스킬 이중 합산 (설계 26 12-06 절)."""
import unittest
from rta_local import threat as T


class CollabDealerTwoFormTests(unittest.TestCase):
    def test_two_form_skills_one_per_slot(self):
        for cid in ('29111', '29112', '29113', '29114', '29115'):
            slots = [s['slot'] for s in T.active_skills(cid)]
            self.assertEqual(len(slots), len(set(slots)), cid)

    def test_single_form_kit_unchanged(self):
        self.assertEqual([s['slot'] for s in T.active_skills('16613')], [1, 2])

    def test_no_data_dealers_get_dealer_kit(self):
        kp = T.kill_priority()
        for cid in ('35711', '27914'):          # 물 프리렌(빛 프리렌 통계), 빛 이안(키트: 방어 무시)
            self.assertGreaterEqual(kp[cid]['raw']['K'], 0.7, cid)
            self.assertGreater(kp[cid]['base'], 35, cid)
        self.assertEqual(kp['35711']['usage_source'], 'sibling')

    def test_order_of_1821_match(self):
        th = {c: T.threat(T.EnemyState(uid='t' + c, cid=c)) for c in ('35711', '26113', '29112')}
        self.assertGreater(th['26113'], th['29112'])          # 소니아 > 쌍둥이천사
        self.assertGreater(th['35711'], 40)                   # 프리렌 25 -> 40+


if __name__ == '__main__':
    unittest.main()
