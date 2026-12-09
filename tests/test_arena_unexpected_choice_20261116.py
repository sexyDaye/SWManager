import unittest
from unittest.mock import Mock
from swmanager.vision import Observation
import test_safety as fixture

class UnexpectedChoice(unittest.TestCase):
    def worker(self,account):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.id=account
        w.cfg['arena_rivals_enabled']=True
        w.remote_ticket={'id':'initial-'+account,'action':'dungeon:death','initial':True,
                         'phase':'requested','expires':1e12,'callback':Mock()}
        w.streak=2;o=Observation('arena_choice',{'arena_action':'arena_choose','arena_xy':[204,260]}, {})
        f.rec.observation=o
        return f,w,o
    def test_automatic_probe_yields_to_return_and_never_starts_battle(self):
        for account in ('account1','account2','account3'):
            f,w,o=self.worker(account)
            w.arena_cycle.tick(o,10)
            self.assertIsNone(w.remote_ticket);self.assertEqual(w.arena_cycle.phase,'return')
            self.assertFalse(w.paused.is_set());self.assertEqual(w.last_action,'arena_choose')
            self.assertFalse(w.arena_cycle.pending_start)
    def test_guards_keep_ticket_and_send_no_input(self):
        for account in ('account1','account2','account3'):
            for guard in ('changed','unstable','manual','paused','emergency','operation','explicit'):
                f,w,o=self.worker(account);ticket=w.remote_ticket
                if guard=='changed':f.rec.observation=Observation('unknown',{}, {})
                if guard=='unstable':w.streak=1
                if guard=='manual':w.store.flag(w.id,'manual_pause',True)
                if guard=='paused':w.paused.set()
                if guard=='emergency':w.emergency.set()
                if guard=='operation':w.operation='pending'
                if guard=='explicit':ticket.pop('initial')
                w.arena_cycle.tick(o,10)
                self.assertIs(w.remote_ticket,ticket,(account,guard));self.assertFalse(f.adb.taps)
