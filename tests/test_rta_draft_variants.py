"""2026-11-08 account2: white Dragon Knight was read as fire 13812 / water 13811.

The bot picked a non-favorite, then could not track its locked team and paused
mid-draft (auto-picks, forced loss). Real frames, mocked nothing but the clock.
"""
import json, time, unittest
from pathlib import Path
import cv2
from PIL import Image
from swmanager.skill_catalog import SkillPlanner
from swmanager.vision import Recognizer
from swmanager.world_arena import Controller
from swmanager.world_arena_live import WorldVision
from swmanager.world_arena_adapter import OWN_ALTERNATE, normalized
from rta_local.runner import PolicyAdapter
from rta_local.policy import LocalController

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'evidence/draft-variant-20261108'


class DraftVariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cv2.setNumThreads(1)
        cls.profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        # 2026-12-04: water knight 13811 left the favorites; replay these 11-08 frames with the roster they were recorded with.
        from tests.recorded_roster import before_20261204
        cls.profile = before_20261204(cls.profile)
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.rec = Recognizer(ROOT / 'profiles/account2.json')

    def adapter(self):
        c = LocalController('account2', self.profile['favorites'], planner=self.planner)
        c.budget.reserve('replay', 30)
        return c, PolicyAdapter('account2', c, WorldVision(ROOT / 'profiles', self.rec.energy_bank), self.profile, ROOT)

    @staticmethod
    def image(name):
        return Image.open(FIX / name).convert('RGB')

    def test_white_knight_tile_is_not_a_fire_or_water_favorite(self):
        _, a = self.adapter()
        im = normalized(self.image('m1-0007-white-checked.jpg'))
        self.assertEqual(a.identity(im[469:542, 490:563])[0], None)       # white, checked
        self.assertEqual(a.identity(im[387:460, 322:395])[0], '13811')    # real water knight
        frame = a.describe(self.image('m1-0007-white-checked.jpg'), time.monotonic())
        self.assertNotIn('13812', frame['available'])
        self.assertNotIn('13811', frame['tentative'])

    def test_real_fire_knight_is_still_available(self):
        _, a = self.adapter()
        frame = a.describe(self.image('m2-0005-fire-available.jpg'), time.monotonic())
        self.assertTrue(frame['verified'])
        self.assertEqual(frame['controls']['pick']['13812'], [204, 970])

    def test_dim_locked_team_portrait_is_identified_but_variant_is_not(self):
        _, a = self.adapter()
        im = normalized(self.image('m1-0011-locked-team.jpg'))
        own = [r['id'] for r in a.roster(im, OWN_ALTERNATE)]
        self.assertIn('13811', own)      # locked water knight, ~50% brightness
        self.assertNotIn('13812', own)   # locked white knight is not the fire one

    def test_planner_never_raises_mid_draft_when_favorites_run_out(self):
        favorites = self.profile['favorites']
        c = Controller('account2', favorites, planner=self.planner)
        c.budget.reserve('m', 30)
        others = [m for m in self.profile['portraits'] if m not in favorites][:2]
        frame = {'verified': True, 'account': 'account2', 'captured_at': 1.0, 'stage': 'pick',
                 'stage_id': 'pick:2:3', 'match_id': 'm', 'own_turn': True, 'own': favorites[:2],
                 'opponent': [], 'tentative': [], 'available': others, 'available_ordered': True,
                 'pick_count': 2, 'confirm_enabled': False}
        action = c.plan(frame, 1.1)
        if others:
            self.assertEqual((action.kind, action.value), ('pick', others[0]))
        frame['available'] = []
        c.data['pending_action'] = None
        self.assertIsNone(c.plan(frame, 1.1))

    def test_stale_swipe_origin_does_not_blank_the_next_matchs_pool(self):
        # Origin 19 survived a pool swipe and hid every tile in later matches.
        _, a = self.adapter()
        a.pool_origin = 19
        frame = a.describe(self.image('m3-0005-stale-origin.jpg'), time.monotonic())
        self.assertTrue(frame['verified'])
        self.assertIn(a.pool_origin, (70, 82))
        self.assertGreaterEqual(len(frame['available']), 8)


if __name__ == '__main__':
    unittest.main()
