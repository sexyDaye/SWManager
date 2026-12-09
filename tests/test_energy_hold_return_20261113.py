"""19:10 stop: cancel-preparation returns to dungeon_list, not village yet."""
import unittest
from swmanager.dungeons import transition
from swmanager.vision import Observation
from tests import test_safety


class EnergyHoldReturn(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def worker(self,account,target='dragon'):
        w,adb,rec=self.f.worker(account)
        rec.profile['size']=[32,32]  # native FakeADB frame; no resolution override
        for action in ('cancel_preparation','raid_cancel_preparation','raid_close','close_map_list','close_repeat_world',
                       'open_repeat','open_cairos','choose_dragon','choose_giant','choose_death','choose_hard'):
            rec.profile['actions'][action]=[4,5]
        w.arena_cycle.enter_energy_hold('insufficient_crystals')
        w.store.flag(account,'dungeon',target)
        w.remote_ticket={'id':'initial-'+account,'action':'dungeon:'+target,'initial':True,
                         'callback':lambda *args:None,'phase':'requested','expires':1e12}
        return w,adb,rec

    def step(self,w,rec,state,facts,now):
        rec.observation=Observation(state,facts,{})
        w.tick(now);w.tick(now+.1)

    def test_empty_repeat_menu_returns_home_before_selecting_a_dungeon_for_every_account(self):
        for account in ('account1','account2','account3'):
            for target in ('dragon','giant','death','raid'):
                with self.subTest(account=account,target=target):
                    w,adb,rec=self.worker(account,target)
                    self.assertEqual(transition(w,Observation('dungeon_world',{'raid_available':True},{}))[0],
                                     'close_repeat_world')
                    self.assertTrue(w.remote_ticket['home_only'])

    def test_worker_acknowledges_cancel_list_world_home_and_stays_held(self):
        for account in ('account1','account2','account3'):
            with self.subTest(account=account):
                w,adb,rec=self.worker(account)
                self.step(w,rec,'restart',{'dungeon':'dragon','difficulty':'hard','repeat':'30'},100)
                self.assertEqual(w.last_action,'cancel_preparation')
                self.step(w,rec,'dungeon_list',{'dungeon':'dragon','hard_visible':True,'hard_unlocked':True},101)
                self.assertEqual(w.last_action,'close_map_list')
                self.assertFalse(w.paused.is_set())
                self.step(w,rec,'dungeon_world',{'raid_available':True},102)
                self.assertEqual(w.last_action,'close_repeat_world')
                self.step(w,rec,'dungeon_home',{'menu':'repeat','energy':9,'wings':1},103)
                self.assertIsNone(w.remote_ticket)
                self.assertTrue(w.arena_cycle.energy_hold.get('settled'))
                taps=len(adb.taps)
                self.step(w,rec,'dungeon_home',{'menu':'repeat','energy':9,'wings':1},150)
                self.assertFalse(w.paused.is_set())
                self.assertEqual(len(adb.taps),taps)

    def test_navigating_out_of_a_list_does_not_select_hard_or_restart(self):
        for account in ('account1','account2','account3'):
            w,adb,rec=self.worker(account)
            action=transition(w,Observation('dungeon_list',{'dungeon':'dragon','hard_unlocked':True},{}))
            self.assertEqual(action[0],'close_map_list')
            self.assertIn('dungeon_world',action[1])

    def test_raid_options_use_the_verified_raid_close_instead_of_cairos_coordinates(self):
        for account in ('account1','account2','account3'):
            for screen in ('difficulty','options'):
                w,adb,rec=self.worker(account,'raid')
                self.assertEqual(transition(w,Observation('dungeon_list',{'raid_screen':screen},{})),
                                 ('raid_close',{'dungeon_world'}))

    def test_fifty_permits_preparation_and_active_battles_are_not_stopped(self):
        for account in ('account1','account2','account3'):
            w,adb,rec=self.worker(account)
            action=transition(w,Observation('restart',{'dungeon':'dragon','difficulty':'hard','repeat':'30','energy':'50'},{}))
            self.assertEqual(action[0],'start')
            self.assertIsNone(transition(w,Observation('running',{'dungeon':'dragon','difficulty':'hard','energy':'9'},{})))
            self.assertIsNone(w.remote_ticket)


if __name__=='__main__':unittest.main()
