"""Policy startup work must not first run during a gameplay observation."""
import copy
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rta_local.policy import LocalController, target_traits
from rta_local.runner import install_local_policy
from swmanager.skill_catalog import SkillPlanner

ROOT=Path(os.environ.get('RTA_TEST_PROJECT_ROOT',Path(__file__).resolve().parents[1]))


class PolicyPreload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')

    def test_preparation_is_idempotent_and_does_not_change_match_or_focus_state(self):
        controller=LocalController('account1',list('abcdefghij'),planner=self.planner)
        before=copy.deepcopy(controller.data)
        draft=object()
        with patch('rta_local.policy.DraftPolicy',return_value=draft) as construct, \
                patch('rta_local.policy.target_traits',return_value={}) as traits:
            controller.prepare_policy()
            controller.prepare_policy()
        construct.assert_called_once_with(self.planner)
        traits.assert_called_once_with()
        self.assertIs(controller.draft_policy,draft)
        self.assertEqual(controller.data,before)

    def test_first_turn_after_preparation_never_reads_catalog_files(self):
        target_traits.cache_clear()
        controller=LocalController('account1',list('abcdefghij'),planner=self.planner)
        controller.budget.reserve('match',30)
        controller.prepare_policy()
        frame={'account':'account1','verified':True,'captured_at':1.0,
               'match_id':'match','stage':'turn','stage_id':'turn:1','own_turn':True}
        with patch.object(Path,'read_text',side_effect=AssertionError('hot-path file read')), \
                patch('rta_local.policy.DraftPolicy',side_effect=AssertionError('hot-path draft construction')):
            self.assertIsNone(controller.plan(frame,1.0))
        self.assertTrue(controller.policy_prepared)

    def test_local_install_prepares_controller_before_publishing_it_to_runtime(self):
        old=SimpleNamespace(favorites=list('abcdefghij'),data={},planner=Mock())
        local=SimpleNamespace(planner=Mock(),prepare_policy=Mock())
        cycle=SimpleNamespace(task={},runtime=SimpleNamespace(controller=old,dispatch=Mock()),
                              adapter=SimpleNamespace(root=ROOT,profile={'catalog':'data-reference/swarfarm/catalog.json'},vision=SimpleNamespace()),
                              w=SimpleNamespace(id='account1',account={},device=Mock()))
        with patch('rta_local.runner.LocalController',return_value=local), \
                patch('rta_local.portrait.PortraitVerifier'), \
                patch('rta_local.portrait.CatalogOpponentPortraits'):
            # The normal install changes the already constructed adapter's
            # class. A tiny compatible mutable object substitutes for the
            # pixel adapter; no capture method is called.
            class MutableAdapter:pass
            adapter=MutableAdapter()
            adapter.__dict__.update(cycle.adapter.__dict__)
            cycle.adapter=adapter
            install_local_policy(cycle)
        local.prepare_policy.assert_called_once_with()
        self.assertIs(cycle.runtime.controller,local)
        self.assertIs(cycle.adapter.controller,local)
        self.assertFalse(cycle.task['hot_reload'])


if __name__=='__main__':unittest.main()
