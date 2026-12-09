"""User 2026-11-13: Arena / Dimension Arena results and yellow energy per account."""
import tempfile
import unittest
from swmanager.battle_log import BattleLog
from swmanager.vision import Observation
import test_safety as fixture


class Log(unittest.TestCase):
    def test_records_rows_and_text(self):
        log = BattleLog(tempfile.mkdtemp())
        log.battle('account1', 'arena', 'victory'); log.battle('account1', 'arena', 'defeat')
        log.battle('account1', 'dimension_arena', 'victory')
        log.energy('account1', used=90); log.energy('account1', used=18, purchased=300)
        row = log.rows()[0]
        self.assertEqual(row[2:6], [2, 1, 1, 50.0])
        self.assertEqual(row[6:8], [1, 1])
        self.assertEqual(row[10:], [108, 300, 0])
        self.assertIn('아레나 1승1패 50%', log.text())


class Hooks(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        import swmanager.battle_log as bl
        bl._SHARED = BattleLog(tempfile.mkdtemp()); self.log = bl._SHARED

    def test_energy_drops_and_purchase_are_counted(self):
        for value in ('300', '291', '282', '582'):
            self.w.track_energy(Observation('running', {'energy': value}, {}))
        c = self.log.report()['total']['a1']
        self.assertEqual((c['energy_used'], c['energy_bought']), (18, 300))

    def test_dimension_arena_result_is_logged(self):
        c = self.w.dimension_arena; c.request('x', lambda *a: None); c.task['in_battle'] = True
        o = Observation('darena_result', {'victory': False}, {}); self.w.streak = 2
        c.tick(o, 0)
        self.assertEqual(self.log.report()['total'][self.w.id]['dimension_arena:defeat'], 1)


if __name__ == '__main__':
    unittest.main()


class RedEnergy(unittest.TestCase):
    def test_red_energy_drops_are_counted(self):
        f = fixture.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        import swmanager.battle_log as bl
        bl._SHARED = BattleLog(tempfile.mkdtemp())
        for red in (128, 123, 118, 118):
            f.w.track_energy(Observation('dimension_running', {'red_energy': red}, {}))
        self.assertEqual(bl._SHARED.report()['total']['a1']['red_used'], 10)


class ArenaMedals(unittest.TestCase):
    """User 2026-11-13: Arena medals are recorded apart from World Arena medals."""
    def test_gains_between_lobby_readings(self):
        import time
        log = BattleLog(tempfile.mkdtemp())
        for value in (900, 908, 920, 9200, 932, 800, 812):     # misread 9200, shop spend 932->800
            log.arena_medal('account1', value)
        gains = log.arena_medal_gains()['account1']
        self.assertEqual(sum(gains['days'].values()), 8 + 12 + 12 + 12)
        self.assertEqual(gains['balance'], 812)
        self.assertEqual(log.report()['total']['account1']['arena_medals'], 44)


class AmeriaResetsAtMidnight(unittest.TestCase):
    """User 2026-11-13: Ameria resets at 00:00 KST; a reading since then is current."""
    def test_reading_since_midnight_is_shown_older_is_not(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from swmanager.reports import resource_chips, ameria_balance_text
        kst = ZoneInfo('Asia/Seoul')
        now = datetime(2026, 11, 13, 15, 0, tzinfo=kst).timestamp()
        morning = datetime(2026, 11, 13, 7, 0, tzinfo=kst).timestamp()
        yesterday = datetime(2026, 11, 12, 23, 0, tzinfo=kst).timestamp()
        chip = lambda stamp: [c for c in resource_chips({'ameria_remaining': 400, 'ameria_updated': stamp}, now) if c[0] == 'ameria'][0]
        self.assertEqual(chip(morning)[2:], ('400', False))
        self.assertEqual(chip(yesterday)[2], '확인 전')
        self.assertIn('00시 초기화', ameria_balance_text({'ameria_remaining': 120, 'ameria_updated': yesterday}, now))
