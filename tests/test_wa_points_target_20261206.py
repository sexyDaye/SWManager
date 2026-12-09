"""2026-12-06 옥절 심판자3: stop World Arena matching once the lobby score reaches `world_arena_stop_at_points`.

docs/okjeol/punisher3-goal-20261206.md. Logic on a bare WorldCycle (no device), plus a replay of real lobby frames
(data-runtime/wa-rating.sqlite3 rows written by wa_audit.rating) through the same OCR the live check uses.
"""
import sqlite3
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class FakeBudget:
    def __init__(self):
        self.data = {'pending': None}

    def practice(self):
        return False


def cycle(target=1200, enabled=True):
    from swmanager.world_arena_live import WorldCycle
    c = object.__new__(WorldCycle)
    c.w = types.SimpleNamespace(id='account2', cfg={}, account={'world_arena_stop_at_points': target} if target else {})
    c.task = {'enabled': enabled}
    controller = types.SimpleNamespace(budget=FakeBudget(), data={})
    c.runtime = types.SimpleNamespace(controller=controller, queue_blocked=False)
    c.saved = 0
    c.save = lambda: setattr(c, 'saved', c.saved + 1)
    return c


LOBBY = {'stage': 'lobby', 'verified': True, 'wings': 12}


class PointsTargetLogic(unittest.TestCase):
    def run_reads(self, c, reads, step=3.0):
        out, now = [], [1000.0]
        with mock.patch('wa_audit.rating.points_by_template', side_effect=[r[0] for r in reads]), \
                mock.patch('swmanager.arena_tier.read_lobby', return_value=(None, None)), \
                mock.patch('swmanager.world_arena_live.time.time', side_effect=lambda: now[0]):
            for _ in reads:
                out.append(c.check_points_target(None, LOBBY))
                now[0] += step
        return out

    def test_below_target_never_blocks(self):
        c = cycle()
        self.assertEqual(self.run_reads(c, [(980, 45900)], step=20), [False])
        self.assertEqual(c.task['lobby_points']['points'], 980)
        self.assertFalse(c.task.get('no_more_matches'))

    def test_confirmed_reach_stops_run(self):
        c = cycle()
        self.assertEqual(self.run_reads(c, [(1200, 480), (1200, 480)]), [True, True])
        self.assertTrue(c.task['no_more_matches'])
        self.assertFalse(c.task['enabled'])
        self.assertEqual(c.task['phase'], 'request_complete')
        self.assertEqual(c.task['target_points_reached']['points'], 1200)
        self.assertTrue(c.runtime.queue_blocked)
        self.assertTrue(c.points_target_reached())

    def test_single_misread_does_not_stop(self):
        c = cycle()
        self.assertEqual(self.run_reads(c, [(1980, 45900), (980, 45900)]), [False, False])
        self.assertFalse(c.task.get('no_more_matches'))
        self.assertTrue(c.task['enabled'])

    def test_misread_far_from_baseline_ignored(self):
        c = cycle()
        c.task['lobby_points'] = {'points': 1000, 'rank': 40000, 'at': 1.0}
        self.assertEqual(self.run_reads(c, [(1209, 900), (1209, 900)], step=20), [False, False])
        self.assertFalse(c.task.get('no_more_matches'))
        # The same value on two visits re-seeds the baseline but never stops on that read.
        self.assertEqual(c.task['lobby_points']['points'], 1209)
        self.assertEqual(self.run_reads(c, [(1000, 40000)], step=20), [False])
        self.assertFalse(c.task.get('no_more_matches'))

    def test_reach_from_baseline(self):
        c = cycle()
        c.task['lobby_points'] = {'points': 1190, 'rank': 520, 'at': 1.0}
        self.assertEqual(self.run_reads(c, [(1200, 480), (1200, 480)]), [True, True])
        self.assertTrue(c.task['no_more_matches'])

    def test_baseline_recovers_after_bad_seed(self):
        c = cycle()
        c.task['lobby_points'] = {'points': 1929, 'rank': 931, 'at': 1.0}
        self.run_reads(c, [(929, 60000), (939, 59000)], step=20)
        self.assertEqual(c.task['lobby_points']['points'], 939)

    def test_unread_points_never_block(self):
        c = cycle()
        self.assertEqual(self.run_reads(c, [(None, None)]), [False])

    def test_accounts_without_target_untouched(self):
        c = cycle(target=None)
        with mock.patch('wa_audit.rating.points_by_template') as read:
            self.assertFalse(c.check_points_target(None, LOBBY))
            read.assert_not_called()

    def test_not_in_lobby_or_match_in_flight(self):
        c = cycle()
        with mock.patch('wa_audit.rating.points_by_template') as read:
            self.assertFalse(c.check_points_target(None, dict(LOBBY, stage='pick')))
            c.runtime.controller.budget.data['pending'] = {'id': 'x'}
            self.assertFalse(c.check_points_target(None, LOBBY))
            read.assert_not_called()

    def test_start_refused_after_target(self):
        c = cycle()
        c.task['lobby_points'] = {'points': 1210, 'rank': 400, 'at': time.time()}
        with self.assertRaises(ValueError) as e:
            c.request_batch_start(30)
        self.assertIn('목표 승점 1200', str(e.exception))
        c.w.account['world_arena_stop_at_points'] = 1300
        self.assertFalse(c.points_target_reached())


class LobbyPointsReplay(unittest.TestCase):
    """The live check reads the same box as wa_audit.rating; recent real lobby frames must agree."""

    def test_recent_lobby_frames(self):
        """Real frames in match order per account: reads mostly agree with wa_audit.rating, and a target just
        above the real score never stops a run despite the misreads (929 as 1929 on 12-06)."""
        db = ROOT / 'data-runtime' / 'wa-rating.sqlite3'
        if not db.exists():
            self.skipTest('no rating db')
        from PIL import Image
        rows = list(sqlite3.connect(db).execute(
            'select account, points, frame from rating where points is not null order by at desc limit 60'))[::-1]
        from wa_audit.rating import points_by_template
        cycles, checked, agree = {}, 0, 0
        for account, points, frame in rows:
            p = ROOT / frame.replace(chr(92), '/')
            if not p.exists():
                continue
            image = Image.open(p).convert('RGB')
            got = (points_by_template(image), None)   # the live check's reader (12-06 22:2x)
            checked += 1
            agree += got[0] == points
            c = cycles.setdefault(account, cycle(target=1100))
            c.points_read_at = 0
            with mock.patch('wa_audit.rating.points_by_template', return_value=got[0]):
                c.check_points_target(image, LOBBY)
                if getattr(c, 'points_confirm', None):
                    c.points_confirm['at'] -= 5
                    c.check_points_target(image, LOBBY)
            self.assertFalse(c.task.get('no_more_matches'), (account, points, got, frame))
        if not checked:
            self.skipTest('no frames kept')
        self.assertGreaterEqual(checked, 10)
        self.assertGreaterEqual(agree / checked, .97)

    def test_okjeol_over_1000_keeps_leading_one(self):
        """12-06 20:15~20:24 live reads said 30/20 while the lobby showed 1030/1020 (Windows OCR dropped the '1')."""
        db = ROOT / 'data-runtime' / 'wa-rating.sqlite3'
        if not db.exists():
            self.skipTest('no rating db')
        from PIL import Image
        from wa_audit.rating import points_by_template
        rows = list(sqlite3.connect(db).execute(
            "select points, frame from rating where account='account2' and points>=1000 order by at desc limit 8"))
        seen = 0
        for points, frame in rows:
            p = ROOT / frame.replace(chr(92), '/')
            if p.exists():
                seen += 1
                self.assertEqual(points_by_template(Image.open(p).convert('RGB')), points, frame)
        if not seen:
            self.skipTest('no frames kept')


if __name__ == '__main__':
    unittest.main()
