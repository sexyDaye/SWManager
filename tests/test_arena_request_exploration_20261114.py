"""An explicit Arena request owns positive wings ahead of an unstarted probe."""
import copy
import unittest
from unittest.mock import patch

from tests import test_safety
from swmanager.vision import Observation


ACCOUNTS=('account1','account2','account3')


class ArenaRequestExploration(unittest.TestCase):
    def setUp(self):
        self.fixture=test_safety.SafetyTests();self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.workers=[self.fixture.worker(account) for account in ACCOUNTS]
        for w,adb,rec in self.workers:
            w.account['exploration']={'target':'chaos5'}
            rec.profile['size']=[1000,562]
            w.streak=2

    def prepare(self,item,wings=4,*,request=True,returning=False,state='dungeon_home'):
        w,adb,rec=item;c=w.exploration_cycle
        c.begin();c.task['probe']=True;c.save()
        if request:
            w.arena_cycle.request={'id':'explicit-'+w.id,'returning':returning,'expires':1e12}
        else:w.arena_cycle.request=None
        facts={'menu':'basic','facility_button':[555,377],'wings':wings}
        if state=='dungeon_map':
            facts.update(arena_layout='arena_world',arena_action='arena_building',
                         world_return_xy=[948,520],arena_xy=[104,138])
        o=Observation(state,facts,{})
        rec.observation=o
        return w,c,o

    def no_touches(self):
        for w,adb,rec in self.workers:self.assertEqual(adb.taps,[],w.id)

    def test_each_account_explicitly_spends_one_to_four_wings(self):
        for item in self.workers:
            for wings in range(1,5):
                with self.subTest(account=item[0].id,wings=wings):
                    w,c,o=self.prepare(item,wings)
                    request=w.arena_cycle.request
                    self.assertTrue(c.release_for_arena(o))
                    self.assertFalse(c.active)
                    self.assertEqual(c.task['suspended_by'],'arena')
                    self.assertIs(w.arena_cycle.request,request)
                    self.assertFalse(w.store.flag(w.id,'exploration_task')['enabled'])
        self.no_touches()

    def test_automatic_threshold_remains_five(self):
        for item in self.workers:
            for wings in (4,5):
                with self.subTest(account=item[0].id,wings=wings):
                    w,c,o=self.prepare(item,wings,request=False)
                    self.assertEqual(c.release_for_arena(o),wings==5)
                    self.assertEqual(c.active,wings==4)
        self.no_touches()

    def test_returning_request_does_not_lower_automatic_threshold(self):
        for item in self.workers:
            for wings in (4,5):
                w,c,o=self.prepare(item,wings,returning=True)
                self.assertEqual(c.release_for_arena(o),wings==5)
        self.no_touches()

    def test_zero_unknown_and_noninteger_wings_do_not_release(self):
        for item in self.workers:
            for wings in (0,None,'4',True):
                w,c,o=self.prepare(item,wings)
                self.assertFalse(c.release_for_arena(o),(w.id,wings))
                self.assertTrue(c.active)
        self.no_touches()

    def test_owned_finance_product_sale_and_start_intents_are_retained(self):
        for item in self.workers:
            for field in ('operation','start_sent','purchase_sent','product_verified','sale_verified'):
                with self.subTest(account=item[0].id,field=field):
                    w,c,o=self.prepare(item)
                    c.task[field]=True;before=copy.deepcopy(c.task)
                    self.assertFalse(c.release_for_arena(o))
                    self.assertEqual(c.task,before)
        self.no_touches()

    def test_worker_operation_or_uncertain_transaction_blocks_handoff(self):
        for item in self.workers:
            w,c,o=self.prepare(item);w.operation='pending-sale'
            self.assertFalse(c.release_for_arena(o));self.assertTrue(c.active)
            w.operation=None
            with patch.object(w.store,'unresolved',return_value=[('pending','purchase','uncertain')]):
                self.assertFalse(c.release_for_arena(o));self.assertTrue(c.active)
        self.no_touches()

    def test_manual_emergency_and_shutdown_stops_are_preserved(self):
        for item in self.workers:
            w,c,o=self.prepare(item)
            for event in (w.emergency,w.stop):
                event.set()
                self.assertFalse(c.release_for_arena(o));self.assertTrue(c.active)
                event.clear()
            w.store.flag(w.id,'manual_pause',True)
            self.assertFalse(c.release_for_arena(o));self.assertTrue(c.active)
            w.store.flag(w.id,'manual_pause',False)
        self.no_touches()

    def test_changing_fresh_frame_never_releases_the_claim(self):
        for item in self.workers:
            w,c,o=self.prepare(item)
            for fresh in (Observation('unknown',{},{}),
                          Observation('dungeon_home',dict(o.facts,wings=3),{})):
                with patch.object(item[2],'recognize',return_value=fresh):
                    self.assertFalse(c.release_for_arena(o));self.assertTrue(c.active)
        self.no_touches()

    def test_explicit_low_wing_handoff_works_from_verified_world_map(self):
        for item in self.workers:
            w,c,o=self.prepare(item,1,state='dungeon_map')
            self.assertTrue(c.release_for_arena(o));self.assertFalse(c.active)
        self.no_touches()

    def test_world_map_still_requires_all_verified_navigation_fields(self):
        for item in self.workers:
            for missing in ('arena_layout','arena_action','world_return_xy'):
                w,c,o=self.prepare(item,1,state='dungeon_map')
                facts=dict(o.facts);facts.pop(missing)
                changed=Observation(o.state,facts,{})
                item[2].observation=changed
                self.assertFalse(c.release_for_arena(changed),(w.id,missing))
                self.assertTrue(c.active)
        self.no_touches()

    def test_claim_with_more_than_two_required_stable_frames_stays_guarded(self):
        for item in self.workers:
            w,c,o=self.prepare(item)
            with patch.dict(w.cfg,stable_frames=3):
                w.streak=2;self.assertFalse(c.release_for_arena(o))
                w.streak=3;self.assertTrue(c.release_for_arena(o))
        self.no_touches()

    def test_other_exploration_phases_are_not_cancelled(self):
        for item in self.workers:
            for phase in ('close_purchase','exit','starting'):
                w,c,o=self.prepare(item);c.task['phase']=phase
                self.assertFalse(c.release_for_arena(o));self.assertTrue(c.active)
        self.no_touches()

    def test_completed_exploration_with_explicit_dungeon_owner_keeps_ownership(self):
        for item in self.workers:
            w,c,o=self.prepare(item)
            o.facts['exploration_complete']=True
            w.remote_ticket={'action':'dungeon:death'}
            self.assertFalse(c.release_for_arena(o));self.assertTrue(c.active)
            w.remote_ticket=None
        self.no_touches()

    def test_idle_probe_waits_for_explicit_arena_even_before_arena_phase_starts(self):
        for item in self.workers:
            w,c,o=self.prepare(item);c.task['enabled']=False
            w.arena_cycle.phase=''
            self.assertFalse(c.idle_probe_due(o,True,False))
        self.no_touches()

    def test_idle_probe_resumes_after_request_clears_or_returns(self):
        for item in self.workers:
            w,c,o=self.prepare(item);c.task['enabled']=False
            w.arena_cycle.phase=''
            self.assertFalse(c.idle_probe_due(o,True,False))
            w.arena_cycle.request['returning']=True
            self.assertTrue(c.idle_probe_due(o,True,False))
            w.arena_cycle.request=None
            self.assertTrue(c.idle_probe_due(o,True,False))
        self.no_touches()

    def test_released_probe_does_not_immediately_reacquire_requested_arena_home(self):
        for item in self.workers:
            w,c,o=self.prepare(item)
            self.assertFalse(c.tick(o,10))
            self.assertFalse(c.active)
            self.assertFalse(c.tick(o,11))
            self.assertFalse(c.active)
            self.assertEqual(c.task['suspended_by'],'arena')
        self.no_touches()


if __name__=='__main__':unittest.main()
