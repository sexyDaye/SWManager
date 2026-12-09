"""Replay the native 10:44:26 Daphnis leader ACK failure without device input."""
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
from swmanager.world_arena import Action
from swmanager.world_arena_adapter import OWN_ALTERNATE, OPP_ALTERNATE
from swmanager.world_arena_live import WorldVision
from swmanager.world_arena_runtime import GuardedDispatcher, LocalRunner
from swmanager.world_arena_screen import normalized

ROOT = Path(os.environ.get('SW_RTA_TEST_ROOT', Path(__file__).resolve().parents[1]))
ARTIFACTS = Path(os.environ.get('SW_RTA_TEST_ARTIFACTS', ROOT))
FIX = ARTIFACTS / 'evidence/rta-leader-ack-20261105'


class LeaderAckReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cv2.setNumThreads(1)
        cls.profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text('utf8'))
        # 2026-11-24: Daphnis (21112), the leader in this 2026-11-05 recording, left the account2
        # pool (docs/design/23-okjeol-ok3.md 5-1). The replay keeps the roster it was recorded with.
        from tests.recorded_roster import recorded_account2
        cls.profile = recorded_account2(cls.profile)
        cls.planner = SkillPlanner.load(ROOT / cls.profile['catalog'])
        cls.rec = Recognizer(ROOT / 'profiles/account2.json')
        # 2026-11-24: account2 now drafts with the Punisher 2+3 capture, whose lead rates pick
        # another leader. These replays check the ACK/confirm sequence for the leader recorded
        # in the evidence, so they keep the Guardian capture the evidence was made with.
        from rta_local import meta_stats
        cls._account_meta = dict(meta_stats.ACCOUNT_META)
        meta_stats.ACCOUNT_META.clear()

    @classmethod
    def tearDownClass(cls):
        from rta_local import meta_stats
        meta_stats.ACCOUNT_META.update(cls._account_meta)

    def adapter(self):
        # These replays test leader ACK/confirm handling for the leader chosen in
        # the 2026-11-05 recording (Daphnis); observed draft data (2026-11-09)
        # would pick another leader, so it is disabled here.
        from unittest.mock import patch
        from rta_local.meta_stats import MetaStats
        stats = patch('rta_local.meta_stats.default_stats', return_value=MetaStats(meta={}, own={}))
        stats.start(); self.addCleanup(stats.stop)
        # 2026-11-20 leader rule (speed > HP > any) would pick another leader; the
        # recorded choice keeps this replay about ACK/confirm handling only.
        rule = patch('swmanager.skill_catalog.best_leader', return_value=None)
        rule.start(); self.addCleanup(rule.stop)
        controller = LocalController('account2', self.profile['favorites'], planner=self.planner)
        controller.budget.reserve('replay', 25)
        adapter = PolicyAdapter('account2', controller,
                                WorldVision(ROOT / 'profiles', self.rec.energy_bank), self.profile, ROOT)
        # A staged run reads only the proposed asset; installed runs exercise
        # the adapter's normal lazy template loading.
        if ARTIFACTS != ROOT:
            adapter.local_leader_masks = [
                (np.asarray(Image.open(path).convert('L')) > 127).astype(np.uint8)
                for path in (ARTIFACTS / 'profiles/templates/world_arena').glob('marker-leader-local-*.png')]
        return controller, adapter

    def describe(self, adapter, name, stamp):
        return adapter.describe(Image.open(FIX / name).convert('RGB'), stamp)

    def test_recorded_leader_is_acknowledged_and_confirm_is_sent_once(self):
        controller, adapter = self.adapter()
        self.describe(adapter, 'ban.jpg', 100)
        before = self.describe(adapter, 'leader-unselected.jpg', 100.1)
        self.assertTrue(before['verified'])
        self.assertIsNone(before['selected_leader'])
        now = [100.1]
        fresh = [before]
        taps, stalls = [], []
        dispatch = GuardedDispatcher(lambda: fresh[0], lambda point: taps.append(point) or True,
                                     lambda: now[0], lambda: False)
        runner = LocalRunner(controller, dispatch, stalls.append)
        action = runner.step(before, now[0])
        self.assertEqual((action.kind, action.value), ('leader', '21112'))
        now[0] = 100.4
        selected = self.describe(adapter, 'leader-selected-daphnis.png', now[0])
        self.assertTrue(selected['verified'])
        self.assertEqual(selected['selected_leader'], '21112')
        self.assertEqual(set(selected['remaining']), {'35913', '15712', '21112', '23711'})
        self.assertNotIn('13812', selected['remaining'])
        self.assertTrue(LocalRunner.accepted(action, selected, LocalRunner.key(before)))
        fresh[0] = selected
        confirmed = runner.step(selected, now[0])
        self.assertEqual(confirmed.kind, 'confirm_leader')
        self.assertEqual(taps, [tuple(before['controls']['leader']['21112']),
                                tuple(selected['controls']['confirm_leader'])])
        now[0] = 100.5
        fresh[0] = {**selected, 'captured_at': now[0], 'confirm_enabled': False}
        runner.step(fresh[0], now[0])
        self.assertIsNone(runner.pending)
        self.assertFalse(stalls)
        self.assertFalse(runner.queue_blocked)
        self.assertEqual(len(taps), 2)

    def test_unselected_live_portraits_and_red_art_do_not_acknowledge_leader(self):
        _, adapter = self.adapter()
        for name in ('ban.jpg', 'leader-unselected.jpg'):
            im = normalized(Image.open(FIX / name))
            for box in OWN_ALTERNATE + OPP_ALTERNATE:
                x1, y1, x2, y2 = box
                self.assertFalse(adapter.red_mark(im[y1:y2, x1:x2], True), (name, box))

    def test_hollow_ban_rings_cannot_be_reclassified_as_leader_shields(self):
        _, adapter = self.adapter()
        im = normalized(Image.open(FIX / 'leader-selected-daphnis.png'))
        ban_crops = []
        for boxes in (OWN_ALTERNATE, OPP_ALTERNATE):
            for x1, y1, x2, y2 in boxes:
                portrait = im[y1:y2, x1:x2]
                if adapter.red_mark(portrait):
                    ban_crops.append(portrait)
                    # Put the real ban ring into the L's location. Position
                    # alone is insufficient; the recorded shape must differ.
                    shifted = np.zeros_like(portrait)
                    shifted[:, :30] = portrait[:, -30:]
                    self.assertFalse(adapter.red_mark(shifted, True))
        self.assertGreaterEqual(len(ban_crops), 2)

    def test_legacy_recorded_leader_reference_still_matches(self):
        _, adapter = self.adapter()
        reference = normalized(Image.open(ROOT / self.profile['draft_reference']))
        from swmanager.world_arena_adapter import OWN
        x1, y1, x2, y2 = OWN[2]
        self.assertTrue(adapter.red_mark(reference[y1:y2, x1:x2], True))

    def test_fresh_wrong_leader_or_missing_selection_blocks_confirmation(self):
        controller, adapter = self.adapter()
        self.describe(adapter, 'ban.jpg', 100)
        selected = self.describe(adapter, 'leader-selected-daphnis.png', 100.2)
        action = controller.plan(selected, 100.2)
        self.assertEqual(action.kind, 'confirm_leader')
        for bad in (None, '35913'):
            taps = []
            dispatcher = GuardedDispatcher(
                lambda: {**selected, 'selected_leader': bad},
                lambda point: taps.append(point) or True, lambda: 100.2, lambda: False)
            self.assertFalse(dispatcher(action, selected))
            self.assertFalse(taps)

    def test_two_visible_leader_badges_are_ambiguous_even_after_cached_choice(self):
        _, adapter = self.adapter()
        self.describe(adapter, 'ban.jpg', 100)
        selected = self.describe(adapter, 'leader-selected-daphnis.png', 100.2)
        self.assertEqual(selected['selected_leader'], '21112')
        im = normalized(Image.open(FIX / 'leader-selected-daphnis.png')).copy()
        # Duplicate the real shield beside an independently locked own unit.
        im[157:189, 123:154] = im[204:236, 327:358]
        ambiguous = adapter.describe(Image.fromarray(im), 100.3)
        self.assertEqual(ambiguous['stage'], 'leader')
        self.assertIsNone(ambiguous['selected_leader'])

    def test_disabled_confirm_and_emergency_still_prevent_input(self):
        controller, adapter = self.adapter()
        self.describe(adapter, 'ban.jpg', 100)
        selected = self.describe(adapter, 'leader-selected-daphnis.png', 100.2)
        action = controller.plan(selected, 100.2)
        for override in ({'confirm_enabled': False}, {'emergency': True}, {'verified': False}):
            taps = []
            dispatcher = GuardedDispatcher(lambda: {**selected, **override},
                                           lambda point: taps.append(point) or True,
                                           lambda: 100.2, lambda: False)
            self.assertFalse(dispatcher(action, selected))
            self.assertFalse(taps)


if __name__ == '__main__':
    unittest.main()
