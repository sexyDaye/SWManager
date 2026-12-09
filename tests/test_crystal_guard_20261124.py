"""2026-11-24 user: "크리 안쓰도록 로직 설계했는데 왜자꾸 30개짜리 크리 충전". The World Boss opened
the I/100/30 crystal shop on an energy shortage (then turned back); with crystals off it
now closes the shortage popup. A crystal drop right after a purchase screen pauses."""
import threading
import time
import unittest
from types import SimpleNamespace

from swmanager.engine import Worker
from swmanager.vision import Observation


def worker(allowed=False):
    w = Worker.__new__(Worker)
    w.id = 'account1'; w.cfg = {'crystal_spending_enabled': allowed}
    w.reasons = []
    w.pause = lambda r: w.reasons.append(r)
    return w


class CrystalGuard(unittest.TestCase):
    def test_drop_after_purchase_screen_pauses(self):
        w = worker()
        w.watch_crystals(Observation('shop', {'balance': '1659'}, {}))
        w.watch_crystals(Observation('purchase_confirm', {}, {}))
        self.assertTrue(w.watch_crystals(Observation('shop', {'balance': '1629'}, {})))
        self.assertEqual(w.reasons, ['crystal_drop_unexplained'])

    def test_drop_without_purchase_screen_only_logs(self):
        w = worker()
        w.watch_crystals(Observation('shop', {'balance': '1659'}, {}))
        with self.assertLogs('swmanager', 'WARNING'):
            self.assertFalse(w.watch_crystals(Observation('shop', {'balance': '1500'}, {})))
        self.assertEqual(w.reasons, [])

    def test_heart_purchase_keeps_crystals_and_does_not_pause(self):
        w = worker()
        w.watch_crystals(Observation('shop', {'balance': '1807'}, {}))
        w.watch_crystals(Observation('purchase_done', {'balance': '1807', 'completed': True}, {}))
        self.assertFalse(w.watch_crystals(Observation('shop', {'balance': '1808'}, {})))
        self.assertEqual(w.reasons, [])


class WorldBossShortage(unittest.TestCase):
    def test_shortage_closes_popup_without_opening_shop(self):
        from swmanager.world_boss import WorldBossCycle

        class Active(WorldBossCycle):
            active = True
        c = Active.__new__(Active)
        sent = []
        e = [threading.Event() for _ in range(3)]
        c.w = SimpleNamespace(id='account1', cfg={}, paused=e[0], emergency=e[1], stop=e[2], streak=2,
                              store=SimpleNamespace(unresolved=lambda a: [], flag=lambda *a: None), operation=None)
        from swmanager.world_boss import day
        c.task = {'enabled': True, 'phase': 'battle', 'id': 'x', 'day': day()}
        c.save = lambda: None
        c.execute = lambda o, name, point, now, **k: sent.append((name, point)) or True
        c.fail = lambda r: sent.append(('fail', r)) or True
        o = Observation('wb_shortage', {'shop_xy': [406, 348], 'close_xy': [742, 157]}, {})
        c.tick(o, 100.0)
        self.assertEqual(sent, [('world_boss_close_shortage', [742, 157])])
        self.assertTrue(c.task['funds_wait'])



class GrantedExplorationPurchase(unittest.TestCase):
    """2026-12-02 08:52 다에: the request's IV purchase (150) must not pause; any other drop still does."""
    def store(self, grant):
        flags = {'crystal_grant': grant}
        return SimpleNamespace(flag=lambda acc, key, *v: flags.__setitem__(key, v[0]) if v else flags.get(key))

    def run_drop(self, grant, before, after):
        w = worker(); w.store = self.store(grant)
        w.watch_crystals(Observation('shop', {'balance': str(before)}, {}))
        w.watch_crystals(Observation('purchase_done', {}, {}))
        return w, w.watch_crystals(Observation('shop', {'balance': str(after)}, {}))

    def test_used_grant_explains_150(self):
        g = {'id': 'g', 'scope': 'exploration', 'request_id': 'r', 'remaining': 0, 'used_at': time.time()}
        w, paused = self.run_drop(g, 833, 683)
        self.assertFalse(paused); self.assertEqual(w.reasons, [])
        w2, paused2 = self.run_drop(g, 683, 533)        # the same grant does not explain a second drop
        self.assertTrue(paused2)

    def test_other_drop_still_pauses(self):
        g = {'id': 'g', 'scope': 'exploration', 'request_id': 'r', 'remaining': 0, 'used_at': time.time()}
        self.assertTrue(self.run_drop(g, 833, 803)[1])
        old = dict(g, used_at=time.time() - 600)
        self.assertTrue(self.run_drop(old, 833, 683)[1])
        self.assertTrue(self.run_drop({}, 833, 683)[1])


if __name__ == '__main__':
    unittest.main()
