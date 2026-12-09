"""Design 25 R1/R3 (2026-11-25): skill-name banners are found and matched to the drafted monsters'
Korean skill names; an enemy's banner starts its cooldown and can identify it by position."""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from rta_local import skill_banner as B
from swmanager.wa_threat_live import ThreatPublisher

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests/fixtures/skill-banner-20261125/racuni-banner.jpg'


def names(cids):
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    return {'%s:%d' % (c, s['slot']): s['name_ko'] for c in cids for s in kb[c]['skills']
            if s.get('name_ko') and not s['passive']}


class Banner(unittest.TestCase):
    def test_live_banner_found_and_matched(self):
        im = Image.open(FIX).convert('RGB')        # live 22:10 capture, '토끼의 민첩함' (Racuni 2)
        boxes = B.find(im)
        self.assertEqual(len(boxes), 1)
        hit = B.best_match(B.read(im, boxes[0]), names(['21012', '25313', '19212', '27213', '26813', '21515']))
        self.assertEqual(hit[0], '21012:2')

    def test_unrelated_text_does_not_match(self):
        self.assertIsNone(B.match('강력한 공격', names(['21012', '25313', '19212'])))


class LevelBadge(unittest.TestCase):
    """2026-11-26 live (옥절 dcc26142): the '40' level badge beside an HP bar was read as a banner."""
    D = FIX.parent

    def test_level_badge_is_not_a_banner(self):
        self.assertEqual(B.find(Image.open(self.D / 'level-badge-false.jpg').convert('RGB')), [])

    def test_real_banner_next_to_a_badge_is_kept(self):
        boxes = B.find(Image.open(self.D / 'banner-near-badge.jpg').convert('RGB'))
        self.assertIn((232, 323), [b[:2] for b in boxes])          # '오랜 기다림(패시브)'
        self.assertNotIn((423, 329), [b[:2] for b in boxes])       # the '40' badge


class EnemySkill(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        (root / 'data-runtime').mkdir()
        self.p = ThreatPublisher('account2', root)
        t = [{'side': 'enemy', 'uid': 'u0', 'id': 'enemy:0', 'point': [300, 200], 'hp': .9},
             {'side': 'enemy', 'uid': 'u1', 'id': 'enemy:1', 'point': [700, 200], 'hp': .9}]
        e = [{'uid': 'u0', 'com2us_id': '25313', 'buffs': []}, {'uid': 'u1', 'buffs': []}]
        self.p.update('m1', 1, '15713', t, e, [{'id': 'a0', 'hp': .9}])

    def test_identified_enemy_skill_starts_cooldown(self):
        uid = self.p.note_enemy_skill('m1', '25313', 3, (310, 230), '메가 임펄스건', .93)
        self.assertEqual(uid, 'u0')
        self.assertGreater(self.p.states['u0'].cd_left.get(3, 0), 0)

    def test_unknown_enemy_identified_by_banner_position(self):
        uid = self.p.note_enemy_skill('m1', '18611', 3, (690, 230), '불사의 기원', .9)
        self.assertEqual(uid, 'u1')
        self.assertEqual(self.p.states['u1'].cid, '18611')

    def test_rough_read_needs_a_second_agreeing_read(self):
        self.assertIsNone(self.p.note_enemy_skill('m1', '14615', 1, (690, 230), '1돜우', .6))
        self.assertIsNone(self.p.states['u1'].cid)
        self.assertEqual(self.p.note_enemy_skill('m1', '14615', 2, (690, 230), '분노해방', .62), 'u1')
        self.assertEqual(self.p.states['u1'].cid, '14615')


if __name__ == '__main__':
    unittest.main()


class IconMatch(unittest.TestCase):
    """2026-11-26 design 29 B: live banner '금단의 갈드르' (볼베르크 22611 slot 3) from 옥절 6cc1f64e."""
    FRAME = 'data-runtime/banner-debug/6cc1f64e4f0f4b5a90818dbf74b98a44-10.jpg'

    def test_icon_names_the_skill_and_rejects_a_non_banner(self):
        import os
        from PIL import Image
        from rta_local.skill_banner import icon_match
        if not os.path.exists(self.FRAME):
            self.skipTest('live frame not present')
        im = Image.open(self.FRAME).convert('RGB')
        cids = ['22611', '34212', '30512', '34712', '16813', '28915', '18611', '16615', '16611', '13812']
        self.assertEqual(icon_match(im, (219, 73, 241, 41), cids)[0], '22611:3')
        self.assertEqual(icon_match(im.resize((1920, 1079)), (219, 73, 241, 41), cids)[0], '22611:3')
        self.assertIsNone(icon_match(im, (634, 297, 96, 43), cids))
