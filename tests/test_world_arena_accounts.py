import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from swmanager.world_arena import Controller,MatchJournal
from swmanager.world_arena_config import validation_accounts,validate_permissions
from swmanager.world_arena_live import WorldCycle
from swmanager.channel_tools import handle


class SharedAccountsTests(unittest.TestCase):
    def test_multiple_accounts_use_same_engine_without_code_changes(self):
        cfg={'world_arena_validation_accounts':['account1','account2','account3']}
        validate_permissions(cfg,{'account1','account2','account3'})
        for account in validation_accounts(cfg):
            cycle=object.__new__(WorldCycle)
            cycle.w=SimpleNamespace(id=account,cfg=cfg)
            cycle.task={'enabled':True,'live_verified':True,'runtime_revision':2}
            cycle.runtime=object();cycle.adapter=object()
            self.assertTrue(cycle.active)
    def test_permission_does_not_certify_or_enable_runtime(self):
        cycle=object.__new__(WorldCycle)
        cycle.w=SimpleNamespace(id='account2',cfg={'world_arena_validation_accounts':['account2']})
        cycle.task={'enabled':True,'live_verified':False,'runtime_revision':2}
        cycle.runtime=object();cycle.adapter=object()
        self.assertFalse(cycle.active)
    def test_permissions_are_active_unique_lists(self):
        for value in ('account3',['account3','account3'],['account4']):
            with self.assertRaises(ValueError):validate_permissions({'world_arena_validation_accounts':value},{'account1','account2','account3'})
        validate_permissions({'world_arena_validation_accounts':[]},{'account1'})
    def test_independent_controllers_and_histories(self):
        with tempfile.TemporaryDirectory() as directory:
            journal=MatchJournal(Path(directory)/'rta.db')
            controllers=[Controller('account'+str(i),list('abcdefghij')) for i in (1,2,3)]
            for i,c in enumerate(controllers):
                c.budget.reserve('match'+str(i),30)
                journal.record('match'+str(i),c.account,'day','victory' if i==0 else 'defeat',30,29)
            self.assertEqual(journal.summary('day','account1')['wins'],1)
            self.assertEqual(journal.summary('day','account2')['losses'],1)
            self.assertEqual(journal.summary('day','account3')['losses'],1)
            self.assertIsNot(controllers[0].data,controllers[1].data)
            with self.assertRaisesRegex(ValueError,'account_mismatch'):
                Controller('account2',list('abcdefghij'),data=controllers[0].data)
            journal.db.close()
    def test_status_works_for_unpermitted_account_without_start(self):
        worker=SimpleNamespace(world_cycle=None)
        commands=SimpleNamespace(manager=SimpleNamespace(cfg={'world_arena_validation_accounts':['account3']}),worker=lambda a:worker)
        reply=handle(commands,'owner','2번 실레나 현황')
        self.assertIn('공통 엔진',str(reply));self.assertNotIn('1경기 검증',str(reply))
    def test_old_rta_history_does_not_replace_a_normal_resource_wait(self):
        from swmanager.reports import world_arena_visible
        status={'state':'dungeon_home','paused':True,'reason':'Insufficient crystals',
                'world_arena':{'enabled':False,'phase':'halted','summary':{'losses':3}}}
        self.assertFalse(world_arena_visible(status))
        self.assertTrue(world_arena_visible({**status,'state':'world_arena_lobby'}))


if __name__=='__main__':unittest.main()
