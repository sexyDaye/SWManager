"""2026-12-11 희옥 (account3), real saved frames.

- 12:47 4ef95a47 (user: "희옥 방금 공격안해서 강제패배됐는데 왜이래"): a manager restart during a battle; the fresh adapter
  had not seen the draft, read every battle frame 'unknown' and the game ended the match for inactivity.
- 12:50 05346ec2 T1 (user: "이타도리유지는 딸피인데 왜 빛아크가 힐을 불발한테줘?"): the ally arrow's HP took the arrow tip
  and the cyan gauge edge as green; 이타도리 at ~2 % read 0.94 and Artamiel's heal went to another ally.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EV = ROOT / 'data-runtime/world-arena-evidence'


def adapter(match=None):
    from swmanager.skill_catalog import SkillPlanner
    from swmanager.world_arena import Controller
    from swmanager.world_arena_adapter import WorldScreenAdapter
    from swmanager.world_arena_live import WorldVision
    from swmanager.vision import Recognizer
    planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
    profile = json.loads((ROOT / 'profiles/world-arena-account3.json').read_text(encoding='utf8'))
    c = Controller('account3', profile['favorites'], planner=planner)
    if match:
        c.budget.reserve(match, 30)
    ad = WorldScreenAdapter('account3', c, WorldVision(ROOT / 'profiles', Recognizer(ROOT / 'profiles/account3.json').energy_bank),
                            profile, ROOT)
    class Quiet:                                                            # no live overlay file
        our_team = ()
        def submit(self, *a, **k):
            return None
        def __getattr__(self, name):
            return None
    ad.threat_publisher = Quiet()
    return c, planner, ad


def image(match, name):
    from PIL import Image
    path = EV / match / (name + '.jpg')
    if not path.exists():
        raise unittest.SkipTest('evidence not kept: %s/%s' % (match, name))
    return Image.open(path).convert('RGB')


class ResumeAfterRestart(unittest.TestCase):
    M = '479a75f4266842bebc3098186ca6ebb3'

    def test_pending_match_resumes_on_our_turn(self):
        im = image(self.M, '0054')
        _, _, ad = adapter(self.M)
        f = ad.describe(im, 0.0)
        self.assertEqual((f['stage'], f.get('actor_com2us_id')), ('turn', '13812'))

    def test_no_pending_match_stays_unknown(self):
        im = image(self.M, '0054')
        _, _, ad = adapter(None)
        self.assertEqual(ad.describe(im, 0.0)['stage'], 'unknown')


class HealTargetHp(unittest.TestCase):
    M = '05346ec2340e4bff8eb9beff14fe2fb9'

    def test_low_itadori_gets_the_heal(self):
        from swmanager.world_arena import catalog_decision
        first, heal = image(self.M, '0031'), image(self.M, '0032')
        c, planner, ad = adapter(self.M)
        f = ad.describe(first, 0.0)
        self.assertEqual(f.get('actor_com2us_id'), '17014')
        c.data['selection'] = {'token': self.M + ':' + f['stage_id'], 'slot': 2, 'skill_id': 1482}
        f = ad.describe(heal, 0.0)
        hp = {a['id']: a['hp'] for a in f['allies']}
        self.assertLess(hp['ally:2'], .1)                       # 이타도리 (was 0.94)
        self.assertTrue(all(v > .9 for k, v in hp.items() if k != 'ally:2'))
        self.assertEqual(catalog_decision(planner, f, 1482, record=False).target_id, 'ally:2')

    def test_strict_fill_ignores_arrow_tip_and_gauge(self):
        import numpy as np
        from swmanager.world_arena_screen import ally_bar_hp
        im = np.zeros((562, 1000, 3), np.uint8)
        im[300:306, 500:560] = (60, 200, 40)                    # 60 px fill
        im[312:316, 500:585] = (60, 110, 123)                   # cyan gauge top edge (was counted)
        self.assertAlmostEqual(ally_bar_hp(im, 540, 280), 60 / 85)
        empty = np.zeros((562, 1000, 3), np.uint8)
        empty[312:316, 500:585] = (40, 190, 232)                # gauge only: an empty bar
        self.assertEqual(ally_bar_hp(empty, 540, 280), 0.0)
        self.assertIsNone(ally_bar_hp(np.zeros((562, 1000, 3), np.uint8), 540, 280))


if __name__ == '__main__':
    unittest.main()
