"""Native second-picker round transition with dim locked portraits."""
import json
import os
import time
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from rta_local.policy import LocalController
from rta_local.runner import PolicyAdapter
from swmanager.skill_catalog import SkillPlanner
from swmanager.vision import Recognizer
from swmanager.world_arena_live import WorldVision
from swmanager.world_arena_runtime import LocalRunner
from swmanager.world_arena_screen import normalized
from swmanager.world_arena_adapter import OWN, OWN_ALTERNATE, OPP, OPP_ALTERNATE

ROOT = Path(os.environ.get('SW_RTA_TEST_ROOT', Path(__file__).resolve().parents[1]))
ARTIFACTS = Path(os.environ.get('SW_RTA_TEST_ARTIFACTS', ROOT))
FIX = ARTIFACTS / 'evidence/rta-dim-layout-20261105'


class DimLayoutReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cv2.setNumThreads(1)
        cls.profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text('utf8'))
        cls.planner = SkillPlanner.load(ROOT / cls.profile['catalog'])
        cls.rec = Recognizer(ROOT / 'profiles/account2.json')

    def adapter(self, account='account2'):
        profile = self.profile if account=='account2' else json.loads((ROOT / f'profiles/rta-local-{account}.json').read_text('utf8'))
        controller = LocalController(account, profile['favorites'], planner=self.planner)
        controller.budget.reserve('replay', 24)
        adapter = PolicyAdapter(account, controller,
                                WorldVision(ROOT / 'profiles', self.rec.energy_bank), profile, ROOT)
        if ARTIFACTS != ROOT:
            adapter.unawakened_star_mask=(np.asarray(Image.open(ARTIFACTS / 'profiles/templates/world_arena/marker-unawakened-star.png').convert('L'))>127).astype(np.uint8)
        return controller, adapter

    def frame(self, adapter, name, stamp):
        return adapter.describe(Image.open(FIX / name).convert('RGB'), stamp)

    def test_dim_committed_pair_allows_new_pair_instead_of_waiting_for_disabled_confirm(self):
        controller, adapter = self.adapter()
        selected = self.frame(adapter, 'pair-selected.jpg', 100)
        self.assertEqual(set(selected['tentative']), {'35913', '13812'})
        self.assertTrue(selected['confirm_enabled'])
        self.assertEqual(controller.plan(selected, 100.1).kind, 'confirm_pick')
        controller.data['pending_action'] = None
        opponent = self.frame(adapter, 'opponent-turn.jpg', 101)
        self.assertEqual(opponent['stage'], 'opponent_pick')
        next_pair = self.frame(adapter, 'next-pair-native.png', 110)
        self.assertTrue(next_pair['verified'])
        self.assertEqual(next_pair['stage_id'], 'pick:2:3')
        self.assertEqual(set(next_pair['own']), {'35913', '13812'})
        self.assertEqual(next_pair['tentative'], [])
        self.assertEqual(next_pair['pick_count'], 2)
        self.assertFalse(next_pair['confirm_enabled'])
        taps, alerts = [], []
        runner = LocalRunner(controller, lambda action, frame: taps.append(action) or True, alerts.append)
        action = runner.step(next_pair, 110)
        self.assertEqual(action.kind, 'pick')
        self.assertNotIn(action.value, {'35913', '13812'})
        self.assertIn(action.value, next_pair['controls']['pick'])
        self.assertFalse(alerts)

    def test_recovery_is_independent_of_old_committed_cache(self):
        _, adapter = self.adapter()
        frame = self.frame(adapter, 'next-pair.jpg', 110)
        self.assertTrue(frame['verified'])
        self.assertEqual(set(frame['own']), {'35913', '13812'})
        self.assertEqual(frame['tentative'], [])

    def test_checked_pool_tiles_without_positive_large_portraits_do_not_invent_own_ids(self):
        _, adapter = self.adapter()
        original = adapter.roster
        def no_own(image, boxes, opponent=False):
            return original(image, boxes, opponent) if opponent else []
        adapter.roster = no_own
        frame = self.frame(adapter, 'next-pair-native.png', 110)
        self.assertEqual(frame['own'], [])
        self.assertEqual(set(frame['tentative']), {'35913', '13812'})
        self.assertFalse(frame['verified'])
        self.assertEqual(frame['stage'], 'draft_unknown')

    def test_account1_one_gold_star_opponent_preserves_locked_first_pick(self):
        controller, adapter = self.adapter('account1')
        frame = self.frame(adapter, 'account1-single-gold-star.png', 110)
        self.assertTrue(frame['verified'])
        self.assertEqual(frame['stage_id'], 'pick:1:2')
        self.assertEqual(frame['own'], ['28915'])
        self.assertEqual(frame['tentative'], ['19215'])
        self.assertEqual(len(frame['opponent']), 2)
        self.assertFalse(frame['confirm_enabled'])
        action = controller.plan(frame, 110.1)
        self.assertEqual(action.kind, 'pick')
        self.assertNotIn(action.value, {'28915', '19215'})
        self.assertIn(action.value, frame['controls']['pick'])

    def test_gold_star_shape_matches_only_the_real_unawakened_slot(self):
        _, adapter = self.adapter('account1')
        im = normalized(Image.open(FIX / 'account1-single-gold-star.png'))
        matches=[]
        for name, boxes in [('own', OWN), ('alternate', OWN_ALTERNATE), ('opponent', OPP), ('opponent_alternate', OPP_ALTERNATE)]:
            for index, (x1,y1,x2,y2) in enumerate(boxes):
                if adapter.unawakened_star(im[y1:y2,x1:x2]):
                    matches.append((name,index))
        self.assertEqual(matches,[('opponent',3)])
        self.assertFalse(adapter.unawakened_star(np.zeros((85,85,3),np.uint8)))
        self.assertFalse(adapter.unawakened_star(np.full((85,85,3),(200,150,20),np.uint8)))

    def test_missing_opponent_star_proof_marks_contradictory_round_unverified(self):
        _, adapter = self.adapter('account1')
        adapter.unawakened_star_mask=None
        frame = self.frame(adapter, 'account1-single-gold-star.png', 110)
        self.assertFalse(frame['verified'])
        self.assertEqual(frame['stage'], 'draft_unknown')


if __name__ == '__main__':
    unittest.main()
