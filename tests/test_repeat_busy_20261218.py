"""2026-12-18 08:48 옥절 (also 12-17 22:09 3번 창): a 30-run repeat battle was running, the village portal was not
found, the idle dungeon entry took the world-map route into Cairos and the game answered
'연속전투 진행 중에는 해당 전투를 진행할 수 없습니다.' -> unknown -> paused. 다에 (08:46) could not find its portal
(.919 < .94) and paused repeat_facility_not_found. All accounts."""
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager.dungeons import transition
from swmanager.kairos_extra import route_point
from swmanager.vision import Recognizer

FIX = Path(__file__).parent / 'fixtures' / 'repeat-busy-20261218'


def worker(action='dungeon:death', phase='selected', initial=True):
    done = []
    w = SimpleNamespace(remote_ticket={'id': 'initial', 'action': action, 'phase': phase, 'initial': initial},
                        expected=None, hold_blocks_restart=lambda o: False, name='2번 계정', done=done)
    w.finish_remote = lambda result, message: done.append((result, message))
    return w


class RepeatBusyNotice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = {a: Recognizer(f'profiles/account{a}.json') for a in (1, 2, 3)}

    def see(self, a, name):
        return self.r[a].recognize(Image.open(FIX / name).convert('RGB'))

    def test_notice_is_read_on_all_profiles(self):
        for a in (1, 2, 3):
            for name in ('account2-repeat-busy-0848.png', 'account3-repeat-busy-1217-2209.png'):
                o = self.see(a, name)
                self.assertEqual((o.state, o.facts.get('ok_xy')), ('dungeon_repeat_busy', [500, 338]), (a, name))

    def test_notice_closes_goes_home_and_starts_nothing(self):
        o = self.see(2, 'account2-repeat-busy-0848.png')
        w = worker()
        action, expected = transition(w, o)
        self.assertEqual(action, 'close_repeat_busy')
        self.assertIn('dungeon_list', expected)
        self.assertTrue(w.remote_ticket.get('home_only') and w.remote_ticket.get('repeat_busy'))
        self.assertLessEqual(time.monotonic() - w.repeat_running_at, 5)
        self.assertEqual(route_point('close_repeat_busy', o.facts), [500, 338])
        home = SimpleNamespace(state='dungeon_home', facts={'menu': 'basic', 'facility_button': None})
        self.assertIsNone(transition(w, home))
        self.assertEqual(w.done[0][0], 'cancelled')

    def test_other_screens_are_not_the_notice(self):
        for a in (1, 2, 3):
            self.assertNotEqual(self.see(a, 'account1-village-portal-0847.png').state, 'dungeon_repeat_busy')


class DaePortal(unittest.TestCase):
    def test_portal_found_on_all_profiles(self):
        for a in (1, 2, 3):
            o = Recognizer(f'profiles/account{a}.json').recognize(
                Image.open(FIX / 'account1-village-portal-0847.png').convert('RGB'))
            self.assertEqual(o.state, 'dungeon_home', a)
            point = o.facts.get('facility_button')
            self.assertTrue(point and abs(point[0] - 542) <= 6 and abs(point[1] - 285) <= 6, (a, point))


class IdleEntryHold(unittest.TestCase):
    def test_hold_constant_and_source(self):
        from swmanager.engine import Worker
        self.assertEqual(Worker.REPEAT_RUNNING_HOLD, 900.0)
        src = Path('swmanager/engine.py').read_text(encoding='utf-8')
        self.assertIn("time.monotonic()-getattr(self,'repeat_running_at',-1e9)>=self.REPEAT_RUNNING_HOLD", src)
        self.assertIn("self.repeat_running_at=time.monotonic()", src)


if __name__ == '__main__':
    unittest.main()
