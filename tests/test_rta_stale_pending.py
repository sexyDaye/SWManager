"""A previous-day queue with no observed result must not block an explicit start forever."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from swmanager.world_arena_live import WorldCycle


def cycle(pending, deferred=None, action=None, runtime_pending=None):
    controller = SimpleNamespace(budget=SimpleNamespace(data={'pending': pending}),
                                 data={'deferred_result': deferred, 'pending_action': action})
    c = SimpleNamespace(runtime=SimpleNamespace(controller=controller, pending=runtime_pending),
                        task={}, save=Mock(), w=SimpleNamespace(id='account2'))
    c.stale_unresulted_pending = lambda: WorldCycle.stale_unresulted_pending(c)
    return c


LOBBY = {'account': 'account2', 'verified': True, 'stage': 'lobby', 'wings': 1}


class StalePendingTests(unittest.TestCase):
    @patch('swmanager.world_arena_live.day', return_value='2026-11-08')
    def test_previous_day_pending_without_result_is_retired_in_lobby(self, _):
        c = cycle({'id': 'm1', 'before': 23, 'queued_day': '2026-11-07'})
        self.assertIsNotNone(c.stale_unresulted_pending())
        self.assertTrue(WorldCycle.retire_stale_pending(c, LOBBY))
        self.assertIsNone(c.runtime.controller.budget.data['pending'])
        self.assertEqual(c.task['abandoned_matches'][0]['id'], 'm1')

    @patch('swmanager.world_arena_live.day', return_value='2026-11-08')
    def test_same_day_queue_or_inflight_input_is_never_retired(self, _):
        for c in (cycle({'id': 'm1', 'before': 23, 'queued_day': '2026-11-08'}),
                  cycle({'id': 'm1', 'before': 23}),
                  cycle({'id': 'm1', 'before': 23, 'queued_day': '2026-11-07'}, deferred={'match_id': 'm1'}),
                  cycle({'id': 'm1', 'before': 23, 'queued_day': '2026-11-07'}, action={'kind': 'pick'}),
                  cycle({'id': 'm1', 'before': 23, 'queued_day': '2026-11-07'}, runtime_pending=('x',))):
            self.assertFalse(WorldCycle.retire_stale_pending(c, LOBBY))
            self.assertIsNotNone(c.runtime.controller.budget.data['pending'])

    @patch('swmanager.world_arena_live.day', return_value='2026-11-08')
    def test_unverified_or_non_lobby_frame_does_not_retire(self, _):
        c = cycle({'id': 'm1', 'before': 23, 'queued_day': '2026-11-07'})
        for frame in ({**LOBBY, 'verified': False}, {**LOBBY, 'stage': 'pick'},
                      {**LOBBY, 'wings': None}, {**LOBBY, 'account': 'account1'}):
            self.assertFalse(WorldCycle.retire_stale_pending(c, frame))


class UnacceptedQueueAfterRestartTests(unittest.TestCase):
    """A queue tap cut off by a restart must not leave a verified idle lobby stuck forever."""
    def runner(self, wings_before=22, action_kind='queue'):
        from swmanager.world_arena_runtime import LocalRunner
        controller = SimpleNamespace(account='account1', data={
            'pending_action': {'kind': action_kind, 'value': None, 'token': 'm1:' + action_kind},
            'deferred_result': None, 'budget': None},
            budget=SimpleNamespace(data={'pending': {'id': 'm1', 'before': wings_before}}))
        persist = Mock(return_value=True)
        return LocalRunner(controller, Mock(), Mock(), persist_queue=persist), controller, persist

    LOBBY = {'account': 'account1', 'verified': True, 'stage': 'lobby', 'wings': 22}

    def test_stable_idle_lobby_with_unspent_wing_retires_after_three_seconds(self):
        r, c, persist = self.runner()
        r.queue_blocked = r.alerted = True
        self.assertTrue(r.retire_unaccepted_queue(self.LOBBY, 100.0))
        self.assertTrue(r.retire_unaccepted_queue(self.LOBBY, 102.0))
        self.assertIsNotNone(c.data['pending_action'])
        self.assertTrue(r.retire_unaccepted_queue(self.LOBBY, 103.1))
        self.assertIsNone(c.data['pending_action'])
        self.assertIsNone(c.budget.data['pending'])
        self.assertFalse(r.queue_blocked)
        persist.assert_called_once()

    def test_spent_wing_other_input_or_in_memory_pending_is_never_retired(self):
        for wings, kind, live in ((23, 'queue', None), (22, 'pick', None), (22, 'queue', ('a', 0, None))):
            r, c, _ = self.runner(wings_before=wings, action_kind=kind)
            r.pending = live
            for t in (100.0, 104.0, 108.0):
                self.assertFalse(r.retire_unaccepted_queue(self.LOBBY, t))
            self.assertIsNotNone(c.data['pending_action'])

    def test_live_queue_cancelled_by_hand_is_cleared_only_after_min_age(self):
        r, c, _ = self.runner()
        r.pending = (SimpleNamespace(kind='queue', token='m1:queue'), 100.0, None)
        self.assertFalse(r.retire_unaccepted_queue(self.LOBBY, 103.0, live=True))   # too young
        self.assertTrue(r.retire_unaccepted_queue(self.LOBBY, 105.5, live=True))
        self.assertTrue(r.retire_unaccepted_queue(self.LOBBY, 108.6, live=True))
        self.assertIsNone(r.pending)
        self.assertIsNone(c.data['pending_action'])
        r2, c2, _ = self.runner()
        r2.pending = (SimpleNamespace(kind='pick', token='m1:pick'), 100.0, None)
        self.assertFalse(r2.retire_unaccepted_queue(self.LOBBY, 120.0, live=True))

    def test_non_lobby_or_unverified_frame_resets_the_clock(self):
        r, c, _ = self.runner()
        self.assertTrue(r.retire_unaccepted_queue(self.LOBBY, 100.0))
        self.assertFalse(r.retire_unaccepted_queue({**self.LOBBY, 'stage': 'matching'}, 101.0))
        self.assertTrue(r.retire_unaccepted_queue(self.LOBBY, 103.5))
        self.assertIsNotNone(c.data['pending_action'])


class DungeonServiceDuringSettlementTests(unittest.TestCase):
    """A finished match's result ACK / wing settlement must not hide a completed dungeon."""
    def cycle(self, pending=None, action=None, deferred=None):
        controller = SimpleNamespace(budget=SimpleNamespace(data={'pending': pending}),
                                     data={'pending_action': action, 'deferred_result': deferred})
        return SimpleNamespace(runtime=SimpleNamespace(controller=controller))

    def test_only_result_settlement_cases(self):
        p = {'id': 'm1', 'before': 7}
        ok = [dict(pending=p, deferred={'match_id': 'm1', 'result': 'defeat'}),
              dict(pending=p, action={'kind': 'close_result', 'token': 'm1:result:close'},
                   deferred={'match_id': 'm1', 'result': 'victory'}),
              dict(action={'kind': 'close_result', 'token': 'm1:result:close'})]
        bad = [dict(), dict(pending=p),                                         # queued / live match
               dict(pending=p, action={'kind': 'queue', 'token': 'm1:queue'}),
               dict(pending=p, action={'kind': 'skill', 'token': 'm1:turn:3:skill'}),
               dict(pending=p, deferred={'match_id': 'other', 'result': 'defeat'})]
        for case in ok:
            self.assertTrue(WorldCycle.only_result_settlement(self.cycle(**case)), case)
        for case in bad:
            self.assertFalse(WorldCycle.only_result_settlement(self.cycle(**case)), case)


class DimensionTabLayoutTests(unittest.TestCase):
    """2026-11-08 captures: three-tab RTA lobby and a village with the arena building selected."""
    def test_three_tab_lobby_and_selected_village_are_recognized(self):
        from pathlib import Path
        from PIL import Image
        from rta_local.entry import LobbyEntry
        from swmanager.vision import Recognizer
        from swmanager.world_arena_live import WorldVision
        root = Path(__file__).resolve().parents[1]
        evidence = root / 'evidence/entry-repair-20261108'
        lobby = Image.open(evidence / 'account1-world-lobby-v3.png').convert('RGB')
        village = Image.open(evidence / 'account2-home-arena-selected.png').convert('RGB')
        rec = Recognizer(root / 'profiles/account2.json')
        vision = WorldVision(rec.path.parent, rec.energy_bank)
        facts = vision.facts(lobby)
        self.assertEqual((facts['stage'], facts['wings']), ('lobby', 29))
        self.assertEqual(vision.facts(village)['stage'], 'unknown')
        entry = LobbyEntry(SimpleNamespace(id='account2', cfg={'_config_path': str(root / 'rta-config.json')}, rec=rec))
        self.assertEqual(entry.describe(village)['action'], 'rta_deselect_village')
        self.assertIsNone(entry.describe(lobby))

    def test_three_tab_lobby_dungeon_complete_badge_below_swc_icon(self):
        from pathlib import Path
        from PIL import Image
        from swmanager.vision import Recognizer
        root = Path(__file__).resolve().parents[1]
        evidence = root / 'evidence/entry-repair-20261108'
        cycle = SimpleNamespace(w=SimpleNamespace(rec=Recognizer(root / "profiles/account1.json")), LOBBY_BADGE_THRESHOLD=WorldCycle.LOBBY_BADGE_THRESHOLD)
        cycle.lobby_badge = lambda scaled: WorldCycle.lobby_badge(cycle, scaled)
        badge = Image.open(evidence / 'account1-lobby-dungeon-badge.png').convert('RGB')
        plain = Image.open(evidence / 'account1-world-lobby-v3.png').convert('RGB')
        x, y, w, h = WorldCycle.dungeon_complete_badge(cycle, badge)
        self.assertTrue(10 <= x <= 30 and 195 <= y <= 215)
        self.assertIsNone(WorldCycle.dungeon_complete_badge(cycle, plain))

    def test_lobby_badge_behind_animated_art_and_absent_lobby(self):
        from pathlib import Path
        from PIL import Image
        from swmanager.vision import Recognizer
        root = Path(__file__).resolve().parents[1]
        evidence = root / 'evidence/entry-repair-20261108'
        cycle = SimpleNamespace(w=SimpleNamespace(rec=Recognizer(root / 'profiles/account2.json')),
                                LOBBY_BADGE_THRESHOLD=WorldCycle.LOBBY_BADGE_THRESHOLD)
        cycle.lobby_badge = lambda scaled: WorldCycle.lobby_badge(cycle, scaled)
        occluded = Image.open(evidence / 'account2-lobby-badge-occluded.jpg').convert('RGB')  # old template .854
        absent = Image.open(evidence / 'account1-lobby-no-badge.jpg').convert('RGB')
        self.assertIsNotNone(WorldCycle.dungeon_complete_badge(cycle, occluded))
        self.assertIsNone(WorldCycle.dungeon_complete_badge(cycle, absent))


if __name__ == '__main__':
    unittest.main()
