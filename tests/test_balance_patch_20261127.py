"""Design 30: 2026-11-27 balance patch in the engine data + 옥절 Occult (Nicki 16115) focus pick."""
import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data-reference'
sys.path.insert(0, str(ROOT / 'tools'))


def load(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def skill(kb, cid, slot):
    return next(s for s in kb['monsters'][cid]['skills'] if s['slot'] == slot)


class PatchedKnowledge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = load(DATA / 'skill-kb.json')
        cls.ko = load(DATA / 'skill-kb-ko.json')
        cls.catalog = load(DATA / 'swarfarm/catalog.json')
        cls.patch = load(DATA / 'balance-patch-20261127.json')

    def test_texts_numbers_and_effects(self):
        nicki = skill(self.kb, '16115', 3)
        self.assertIn('2턴간 낙인', nicki['text_ko'])
        self.assertAlmostEqual(nicki['multiplier'], 1.555, places=2)          # 1.44 x 1.08
        self.assertIn('피해를 경감시키는 강화 효과를 무시', skill(self.kb, '16612', 1)['text_ko'])
        self.assertNotIn('체력을 회복', skill(self.kb, '16612', 1)['text_ko'])
        for cid in ('35911', '36515'):
            self.assertIn('60% 미만', skill(self.kb, cid, 1)['text_ko'])
        shi = skill(self.kb, '16811', 3)
        self.assertEqual(shi['hits'], 5)
        self.assertIn('5회 공격', shi['text_ko'])
        stark = skill(self.kb, '35912', 3)
        self.assertEqual((stark['base_cooldown'], stark['cooldown']), (4, 3))
        self.assertIn('(쿨타임 4턴)', stark['text_ko'])
        self.assertIn('100%씩 감소', skill(self.kb, '36415', 3)['text_ko'])
        self.assertIn('최대로', skill(self.kb, '26114', 3)['text_ko'])
        self.assertEqual(self.kb['monsters']['18414']['leader_ko'], '아군 몬스터의 체력이 22% 증가합니다.')
        self.assertIn('효과 적중 25%', self.kb['monsters']['16115']['awaken_ko'])
        # collected Korean text follows (build_skill_kb input)
        self.assertIn('2턴간 낙인', next(s for s in self.ko['monsters']['16115']['skills'] if s['slot'] == 3)['text_ko'])
        # catalog effects for the draft/planner
        cm = self.catalog['monsters']['16115']
        s3 = next(self.catalog['skills'][str(i)] for i in cm['skill_ids'] if self.catalog['skills'][str(i)]['slot'] == 3)
        self.assertIn('Brand', [e['name'] for e in s3['effects']])
        hw = self.catalog['monsters']['33213']
        s3 = next(self.catalog['skills'][str(i)] for i in hw['skill_ids'] if self.catalog['skills'][str(i)]['slot'] == 3)
        self.assertNotIn('Silence', [e['name'] for e in s3['effects']])
        self.assertEqual(self.catalog['monsters']['18414']['leader_skill']['attribute'], 'HP')

    def test_patch_is_idempotent(self):
        import apply_balance_patch as tool
        kb, ko, cat = copy.deepcopy(self.kb), copy.deepcopy(self.ko), copy.deepcopy(self.catalog)
        report = tool.apply(self.patch, kb, ko, cat)
        self.assertFalse([r for r in report if r['problems']])
        self.assertTrue(all(r['changed'] in (['already applied'], []) for r in report))
        self.assertEqual(kb, self.kb)
        self.assertEqual(cat, self.catalog)

    def test_catalog_manifest_and_planner(self):
        raw = (DATA / 'swarfarm/catalog.json').read_bytes()
        manifest = load(DATA / 'swarfarm/catalog.manifest.json')
        self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest['catalog_sha256'])
        self.assertIn('2026-11-27', manifest['balance_patches'])
        from swmanager.skill_catalog import SkillPlanner
        self.assertIn('16115', SkillPlanner.load(DATA / 'swarfarm/catalog.json').monsters)


class OkjeolRoster(unittest.TestCase):
    def test_favorites_match_the_game_list(self):
        profile = load(ROOT / 'profiles/rta-local-account2.json')
        fav = profile['favorites']
        # 2026-12-04 16:4x 즐겨찾기 교체 (user): 37 -> 39 (evidence/user-rosters-20261204/account2-favorites-*.png)
        self.assertEqual(len(fav), 39)
        self.assertEqual(len(set(fav)), 39)
        for cid in ('13811', '14512', '26312', '28615', '30614'):
            self.assertNotIn(cid, fav)
        for cid in ('17012', '28311', '29111', '20513', '14712', '21113', '33112'):
            self.assertIn(cid, fav)
        self.assertIn('16115', fav)
        self.assertNotIn('19215', fav)            # user: 암이프리트 removed
        self.assertNotIn('33813', fav)
        for cid in fav:
            self.assertTrue((ROOT / profile['portraits'][cid]).exists(), cid)

    def test_nicki_is_ranked_like_any_other_monster(self):
        # 2026-12-04 00:1x user ("암니키 꼭 고르는 로직 없애요, 통계대로 유리한 픽만"): account 2 has no fixed core.
        from rta_local.policy import DraftPolicy
        self.assertNotIn('account2', DraftPolicy.FIXED_CORE)
        self.assertEqual(DraftPolicy.FIXED_CORE['account3'], ('13812', '21815', '21414', '30415', '18611'))

    def _old_nicki_is_the_first_pick_whenever_free(self):     # 11-27 rule, removed 12-04 (kept for history)
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import DraftPolicy
        planner = SkillPlanner.load(DATA / 'swarfarm/catalog.json')
        policy = DraftPolicy(planner)
        fav = load(ROOT / 'profiles/rta-local-account2.json')['favorites']
        # 2026-11-29: the opener (nothing visible) never shows the core; 2026-12-01 design 33: it follows top players'
        # first picks. Nicki is secured at our next pick turn.
        self.assertNotEqual(policy.pick_order(fav, [], 'account2')[0], '16115')
        self.assertEqual(policy.pick_order(fav, ['15713'], 'account2', opponents=('16813',))[0], '16115')
        self.assertNotEqual(policy.pick_order(fav, [], 'account2', opponents=('16115',))[0], '16115')
        self.assertNotEqual(policy.pick_order(fav, ['16115'], 'account2')[0], '16115')
        self.assertEqual(DraftPolicy.FIXED_CORE['account3'], ('13812', '21815', '21414', '30415', '18611'))


if __name__ == '__main__':
    unittest.main()
