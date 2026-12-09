"""Skill selection must settle before a basic fallback may replace it."""
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock

from swmanager.world_arena import Action, Controller
from swmanager.skill_catalog import SkillPlanner
import swmanager.world_arena_runtime as installed

ROOT = Path(installed.__file__).resolve().parents[1]
if os.environ.get('RTA_RUNTIME_UNDER_TEST'):
    spec = importlib.util.spec_from_file_location('swmanager._skill_settle_runtime', os.environ['RTA_RUNTIME_UNDER_TEST'])
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
else:
    runtime = installed
LocalRunner, GuardedDispatcher = runtime.LocalRunner, runtime.GuardedDispatcher


class SkillFallbackSettleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # When testing a staged module, locate the real catalogue on PYTHONPATH.
        cls.root = (ROOT if (ROOT/'data-reference/swarfarm/catalog.json').is_file() else
                    next(Path(p) for p in os.environ.get('PYTHONPATH','').split(os.pathsep)
                         if (Path(p)/'data-reference/swarfarm/catalog.json').is_file()))
        cls.planner = SkillPlanner.load(cls.root/'data-reference/swarfarm/catalog.json')

    def setUp(self):
        self.controller = Controller('account1', list('abcdefghij'), planner=self.planner)
        self.controller.budget.reserve('match', 30)
        self.clock = 1.0
        self.fresh = None
        self.tap = Mock(return_value=True)
        self.reports = []
        self.dispatch = GuardedDispatcher(lambda: self.fresh, self.tap, lambda: self.clock, lambda: False)
        self.runner = LocalRunner(self.controller, self.dispatch, self.reports.append)

    def frame(self, now, **changes):
        return {**dict(account='account1', verified=True, captured_at=now,
                       match_id='match', stage='turn', stage_id='turn1', own_turn=True,
                       actor_id='a', actor_com2us_id=14712, monster_identity_verified=True,
                       combat_state_verified=True, actor_state={'id':'a','hp':1},
                       allies=[{'id':'a','hp':1}], enemies=[{'id':'e','hp':1,'affinity':'green'}],
                       ready_skills={'1005':True,'1010':True},
                       valid_skill_targets={'1005':['e'],'1010':['e']},
                       selected_skill=1, size=(1000,562),
                       controls={'skill':{'1':[700,500],'2':[800,500]}, 'target':{'e':[100,100]}}),
                **changes}

    def step(self, frame, fresh=None):
        self.clock = frame['captured_at']
        self.fresh = frame if fresh is None else fresh
        return self.runner.step(frame, self.clock)

    def select_higher(self, now=1.0):
        action = self.step(self.frame(now))
        self.assertEqual((action.kind,action.value),('skill',2))
        return action

    def test_missing_ack_at_half_second_does_not_overwrite_higher_skill(self):
        original = self.select_higher()
        self.assertIsNone(self.step(self.frame(1.5)))
        self.assertEqual(self.runner.pending[0], original)
        self.assertEqual(self.controller.data['selection']['slot'], 2)
        self.tap.assert_called_once_with((800,500))
        self.assertFalse(self.reports)

    def test_selection_grace_starts_at_dispatch_not_earlier_turn_observation(self):
        self.runner.stage = self.runner.key(self.frame(1.0))
        self.runner.started = self.runner.last_progress = 1.0
        # A late legal action already selected by policy is still given time
        # from its actual send, independent of the old turn start timestamp.
        self.runner.FALLBACK_SECONDS = 10
        original = self.select_higher(2.0)
        self.assertIsNone(self.step(self.frame(2.5)))
        self.assertEqual(self.runner.pending[0], original)
        self.tap.assert_called_once_with((800,500))

    def test_higher_target_remains_immediate_after_fresh_ack(self):
        self.select_higher()
        action = self.step(self.frame(1.5, selected_skill=2))
        self.assertEqual((action.kind,action.value),('target','e'))
        self.assertEqual(self.tap.call_count,2)
        self.assertEqual(self.tap.call_args.args,((100,100),))
        self.assertFalse(self.reports)

    def test_pending_fallback_guard_detects_late_ack_and_restores_original(self):
        original = self.select_higher()
        self.assertIsNone(self.step(self.frame(2.3), self.frame(2.3,selected_skill=2)))
        self.assertTrue(self.dispatch.fallback_selection_arrived)
        self.assertEqual(self.runner.pending[0],original)
        self.assertEqual(self.controller.data['selection']['slot'],2)
        self.assertEqual(self.controller.data['pending_action']['value'],2)
        self.tap.assert_called_once_with((800,500))
        action = self.step(self.frame(2.4,selected_skill=2))
        self.assertEqual((action.kind,action.value),('target','e'))
        self.assertEqual(self.tap.call_count,2)
        self.assertIn(original.token,self.controller.data['acked'])
        self.assertFalse(self.reports)

    def test_genuinely_unapplied_selection_can_fall_back_after_grace(self):
        self.select_higher()
        action = self.step(self.frame(2.3))
        self.assertEqual((action.kind,action.value),('skill',1))
        self.assertEqual(self.controller.data['selection']['slot'],1)
        self.assertEqual(self.tap.call_args.args,((700,500),))
        attack = self.step(self.frame(2.4,selected_skill=1))
        self.assertEqual((attack.kind,attack.value),('target','e'))
        self.assertFalse(self.reports)

    def test_guard_failure_also_restores_uncommitted_fallback(self):
        original = self.select_higher()
        self.step(self.frame(2.3),self.frame(2.3,controls={}))
        self.assertEqual(self.runner.pending[0],original)
        self.assertEqual(self.controller.data['selection']['slot'],2)
        self.assertEqual(self.controller.data['pending_action']['value'],2)
        self.tap.assert_called_once_with((800,500))

    def test_recent_ack_with_empty_target_mask_does_not_immediately_reselect_basic(self):
        self.select_higher()
        missing = {'1005':['e'],'1010':[]}
        self.assertIsNone(self.step(self.frame(1.5,selected_skill=2,valid_skill_targets=missing)))
        self.assertEqual(self.controller.data['selection']['slot'],2)
        self.assertIsNone(self.runner.pending)
        self.assertIsNone(self.step(self.frame(1.8,selected_skill=2,valid_skill_targets=missing)))
        self.tap.assert_called_once_with((800,500))
        action = self.step(self.frame(1.9,selected_skill=2))
        self.assertEqual((action.kind,action.value),('target','e'))
        self.assertFalse(self.reports)

    def test_post_ack_fallback_guard_preserves_selection_and_skill_ack(self):
        original = self.select_higher()
        missing = {'1005':['e'],'1010':[]}
        self.step(self.frame(1.1,selected_skill=2,valid_skill_targets=missing))
        self.step(self.frame(2.4,valid_skill_targets=missing),self.frame(2.4,selected_skill=2))
        self.assertEqual(self.controller.data['selection']['slot'],2)
        self.assertIn(original.token,self.controller.data['acked'])
        self.assertIsNone(self.runner.pending)
        self.tap.assert_called_once_with((800,500))
        action = self.step(self.frame(2.5,selected_skill=2))
        self.assertEqual((action.kind,action.value),('target','e'))
        self.assertFalse(self.reports)

    def test_persistent_planning_fresh_selection_disagreement_remains_bounded(self):
        self.select_higher()
        for now in (2.3, 6.0, 13.1):
            self.step(self.frame(now),self.frame(now,selected_skill=2))
        self.assertTrue(self.runner.queue_blocked)
        self.assertEqual([e['reason'] for e in self.reports],['no_usable_action'])
        self.tap.assert_called_once_with((800,500))

    def test_native_both_account_replays_reject_stale_basic_after_fresh_s2(self):
        recordings = (
            ('a56c30364d484c1bb0df4f9ec7bddbb0','0067.json'),
            ('7579075fa9504748b6e57cdb9e26095e','0028.json'),
        )
        for match,name in recordings:
            with self.subTest(recording=name):
                path=self.root/'evidence/rta-skill-fallback-20261105'/(match+'-'+name)
                data=json.loads(path.read_text(encoding='utf8'))
                self.assertEqual(data['action'],{'kind':'skill','value':1})
                self.assertEqual(data['policy_evidence']['selected_skill'],1)
                fresh_observation=data['recent_frames'][-1]
                self.assertEqual(fresh_observation['selected_skill'],2)
                self.assertTrue(fresh_observation['verified'])
                actor=fresh_observation['actor_com2us_id']
                planned=self.frame(4.0,account=data['account'],match_id=match,
                    stage_id=data['stage_id'],actor_id=actor,selected_skill=1,_fallback_from_skill=2)
                self.clock=4.0
                self.fresh={**planned,'selected_skill':2}
                self.assertFalse(self.dispatch(Action('skill',1,'fallback'),planned))
                self.assertTrue(self.dispatch.fallback_selection_arrived)
        self.tap.assert_not_called()


if __name__ == '__main__':unittest.main()
