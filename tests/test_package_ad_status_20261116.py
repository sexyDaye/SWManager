import time,unittest
import test_safety
from swmanager.vision import Observation
from swmanager.reports import account_summary,tower_foreground,tower_activity,resource_chips,readable_summary

class PackageAd(unittest.TestCase):
    def test_ad_overrides_stale_tower_and_world_for_all_accounts(self):
        for account in ('account1','account2','account3'):
            s={'id':account,'state':'dungeon_promotion','last_seen':time.time(),
               'tower':{'enabled':True,'mode':'hard','phase':'return','current_floor':100},
               'observed_activity':{'state':'dungeon_promotion','facts':{'close_verified':True}}}
            self.assertFalse(tower_foreground(s));self.assertNotIn('하드',tower_activity(s))
            c=account_summary(s);self.assertEqual(c['title'],'광고·게임 안내')
            self.assertEqual(c['progress'],'광고 닫는 중');resource_chips(s)
            self.assertNotIn('시탑 진행',str(readable_summary(s)))
    def test_transient_exploration_hold_recovers_on_verified_ad_not_manual_pause(self):
        f=test_safety.SafetyTests();f.setUp()
        try:
            w=f.w;e=w.exploration_cycle
            e.task={'enabled':True,'phase':'claim','unknown_since':time.time()-600}
            w.pause('exploration_screen_unverified')
            o=Observation('dungeon_promotion',{'close_verified':True,'close_xy':[974,66]}, {})
            w.rec.observation=o
            self.assertTrue(e.recover(o));self.assertFalse(w.paused.is_set())
            self.assertNotIn('unknown_since',e.task)
            w.store.flag(w.id,'manual_pause',True);w.paused.set()
            self.assertFalse(e.recover(o));self.assertTrue(w.paused.is_set())
        finally:f.doCleanups()
