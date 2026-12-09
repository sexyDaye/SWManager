"""All accounts settle finished red-energy rewards before resuming their RTA batch."""
import time
import unittest
from unittest.mock import Mock
from types import SimpleNamespace
import test_safety as fixture
from swmanager.vision import Observation
from swmanager.world_arena_live import WorldCycle


class DimensionSettlement(unittest.TestCase):
    def setUp(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        self.w=f.w;self.w.streak=2
        self.service={'phase':'folding','at':time.time()-3600}
        self.batch={'id':'existing-batch','limit':30,'until_empty':True}
        self.w.world_cycle=Mock(task={'dungeon_service':self.service,'batch_request':self.batch})
        self.w.arena_cycle.tap=Mock(return_value=True)

    def run_state(self,state,facts=None):
        return self.w.rta_dungeon_service_holds(self.service,Observation(state,facts or {},{}),100)

    def test_all_accounts_cancel_discard_prompt_before_stale_timeout(self):
        for account in ('account1','account2','account3'):
            for state,facts in (('dungeon_rewards_pending',{'arena_xy':[587,340]}),
                                ('dimension_rewards_pending',{'cancel_xy':[588,340]})):
                self.w.id=account;self.service.update(phase='folding',at=time.time()-3600,pending_cancel_attempts=0)
                self.assertTrue(self.run_state(state,facts))
                self.assertEqual(self.service['phase'],'opening')
                self.assertEqual(self.w.arena_cycle.tap.call_args.args[1],'cancel_unsettled_rewards')
                self.assertEqual(self.batch['id'],'existing-batch')
                self.assertFalse(self.w.paused.is_set())

    def test_finished_owned_inferas_uses_sale_exit_not_close(self):
        self.w.dimension_cycle.task={'regions':['inferath'],'enabled':False,'phase':'background_for_world_arena'}
        self.assertTrue(self.run_state('dimension_finished',{'region':'inferath','stage':5,'red_energy':7,'count':23}))
        self.assertTrue(self.w.dimension_cycle.exiting)
        self.assertEqual(self.service['phase'],'dimension_exit')
        self.assertFalse(self.w.dimension_cycle.task['sale_verified'])
        self.w.arena_cycle.tap.assert_not_called()

    def test_other_region_cannot_be_adopted(self):
        self.w.dimension_cycle.task={'regions':['inferath']}
        self.run_state('dimension_finished',{'region':'karzhan','stage':5})
        self.assertTrue(self.w.paused.is_set());self.w.arena_cycle.tap.assert_not_called()

    def test_dimension_sale_delegates_to_audited_engine(self):
        self.service.update(phase='dimension_exit',at=time.time())
        self.w.dimension_cycle=Mock(active=True)
        self.w.dimension_cycle.tick.return_value=False
        self.assertFalse(self.run_state('sell_select',{'targets':'1'}))
        self.w.world_cycle.finish_dungeon_service.assert_not_called()

    def test_red_resource_cannot_authorize_ordinary_preparation(self):
        for value,age,allowed in ((49,0,False),(50,0,True),(500,61,False),(None,0,False)):
            self.service.update(phase='preparing',at=time.time(),dimension_settled=True,
                                energy_snapshot={'value':value,'at':time.time()-age})
            self.assertEqual(self.run_state('restart',{'red_energy':500}),not allowed)
            self.assertEqual(self.service['phase'],'preparing' if allowed else 'canceling')

    def test_home_yellow_energy_snapshot_is_saved(self):
        self.service.update(phase='preparing',at=time.time(),dimension_settled=True)
        self.assertFalse(self.run_state('dungeon_home',{'energy':50,'red_energy':7}))
        self.assertEqual(self.service['energy_snapshot']['value'],50)

    def test_energy_gate_retires_initial_ticket_before_returning(self):
        self.service.update(phase='preparing',at=time.time(),dimension_settled=True)
        self.w.remote_ticket={'initial':True}
        self.w.finish_remote=Mock()
        self.run_state('restart')
        self.w.finish_remote.assert_called_once()
        self.assertEqual(self.w.finish_remote.call_args.args[0],'cancelled')

    def test_completed_ordinary_result_is_settled_after_dimension_exit(self):
        self.service.update(phase='dimension_exit',at=time.time())
        self.w.dimension_cycle=Mock(active=False)
        self.w.dimension_cycle.tick.return_value=False
        self.w.store.flag(self.w.id,'dungeon','death')
        self.assertFalse(self.run_state('finished',{'dungeon':'death','battle_supported':True,'energy':'75'}))
        self.assertEqual(self.service['phase'],'settling')

    def test_unacknowledged_cancel_is_bounded(self):
        self.service['pending_cancel_attempts']=3
        self.run_state('dungeon_rewards_pending',{'arena_xy':[587,340]})
        self.assertTrue(self.w.paused.is_set());self.w.arena_cycle.tap.assert_not_called()

    def test_cancel_returns_to_verified_same_lobby(self):
        self.service.update(phase='canceling',at=time.time())
        self.w.world_cycle.facts.return_value={'verified':True,'stage':'lobby'}
        self.run_state('unknown')
        self.w.world_cycle.finish_dungeon_service.assert_called_once_with(lobby_verified=True)


    def test_verified_restart_finishes_only_its_initial_ticket(self):
        self.service.update(phase='started',at=time.time(),dimension_settled=True,target='death')
        self.w.remote_ticket={'initial':True,'phase':'started'}
        self.w.finish_remote=Mock()
        self.run_state('running',{'dungeon':'death','battle_supported':True})
        self.w.finish_remote.assert_called_once()

    def test_pending_sale_keeps_its_owner_without_navigation(self):
        self.service.update(phase='dimension_exit',at=time.time())
        self.w.dimension_cycle=Mock(active=True)
        self.w.dimension_cycle.tick.return_value=False
        self.w.operation='existing-sale'
        self.run_state('sell_confirm',{'sale_confirmed':'true'})
        self.assertEqual(self.w.operation,'existing-sale')
        self.w.arena_cycle.tap.assert_not_called()


class StaleDimensionBadge(unittest.TestCase):
    def test_all_accounts_release_only_a_verified_settled_dimension(self):
        for account in ('account1','account2','account3'):
            task={}
            worker=SimpleNamespace(id=account,account={'sale_conditions_confirmed':True},
                                   dimension_cycle=SimpleNamespace(task=task))
            cycle=SimpleNamespace(w=worker,task={'dimension_badge_ignored_until':time.time()+14400},runtime=None)
            self.assertEqual(WorldCycle.dungeon_service_block(cycle),'dimension_left_running')
            task.update(enabled=False,phase='exited',sale_verified=False)
            self.assertEqual(WorldCycle.dungeon_service_block(cycle),'dimension_left_running')
            task['sale_verified']=True
            self.assertEqual(WorldCycle.dungeon_service_block(cycle),'no_runtime')
            task.update(enabled=True,phase='running')
            self.assertEqual(WorldCycle.dungeon_service_block(cycle),'dimension_left_running')


if __name__=='__main__':unittest.main()
