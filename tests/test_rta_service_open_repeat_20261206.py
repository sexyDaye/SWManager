"""2026-12-06 18:22 다에: 마을 경로의 완료 던전 정산이 전투 메뉴(연속전투 탭)에서 2분 멈춤 (설계 09 같은 날 절).

사용자: "다에계정 왜저래 ? 상태리셋하고 월드아레나 돌려도 먹통이네".
'opening' 단계에서 menu='repeat' 마을 화면이면 연속전투 창을 열어(새 화면 재확인 탭) 기존 판매 흐름으로 넘긴다.
"""
import time
import unittest
from unittest.mock import Mock
import test_safety as fixture
from swmanager.vision import Observation

REPEAT_HOME = {'menu': 'repeat', 'energy': 44, 'red_energy': 84, 'arena_action': 'arena_deselect'}


class ServiceOpenRepeat(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def worker(self, n, **service):
        w, adb, _ = self.f.worker('account%d' % n)
        w.streak = 2
        w.rec.profile.setdefault('actions', {})['open_repeat'] = [899, 984]
        w.rec.profile['size'] = [1920, 1080]
        svc = {'phase': 'opening', 'at': time.time() - 5, 'origin': 'entry', **service}
        w.world_cycle = Mock(task={'dungeon_service': svc}, active=False)
        w.arena_cycle.tap = Mock(return_value=True)
        return w, svc

    def test_all_accounts_open_the_repeat_window_from_the_battle_menu(self):
        for n in (1, 2, 3):
            w, svc = self.worker(n)
            self.assertTrue(w.rta_dungeon_service_holds(svc, Observation('dungeon_home', REPEAT_HOME, {}), 100))
            args = w.arena_cycle.tap.call_args.args
            self.assertEqual((args[1], args[2]), ('service_open_repeat', [468, 512]), n)
            self.assertEqual(svc['open_repeat_taps'], 1)
            self.assertEqual(svc['phase'], 'opening')
            self.assertFalse(w.paused.is_set())
            # The opened result screen continues the existing audited sale flow.
            self.assertFalse(w.rta_dungeon_service_holds(
                svc, Observation('finished', {'battle_supported': True, 'dungeon': 'death'}, {}), 102))
            self.assertEqual(svc['phase'], 'settling')

    def test_spacing_and_three_attempt_limit(self):
        w, svc = self.worker(1)
        o = Observation('dungeon_home', REPEAT_HOME, {})
        w.rta_dungeon_service_holds(svc, o, 100)
        w.rta_dungeon_service_holds(svc, o, 101)          # within 5 s: no second tap
        self.assertEqual(w.arena_cycle.tap.call_count, 1)
        for _ in range(5):
            svc['open_repeat_at'] -= 10
            w.rta_dungeon_service_holds(svc, o, 200)
        self.assertEqual(w.arena_cycle.tap.call_count, 3)

    def test_not_for_other_menus_phases_or_unsafe_states(self):
        cases = [('basic', {}, None), ('repeat', {'phase': 'settling'}, None),
                 ('repeat', {}, 'operation'), ('repeat', {}, 'unresolved')]
        for menu, service, unsafe in cases:
            w, svc = self.worker(2, **service)
            if unsafe == 'operation':
                w.operation = 'op'
            elif unsafe == 'unresolved':
                w.store.unresolved = Mock(return_value=[('op', 'sale', 'uncertain')])
            w.rta_dungeon_service_holds(svc, Observation('dungeon_home', dict(REPEAT_HOME, menu=menu), {}), 100)
            names = [c.args[1] for c in w.arena_cycle.tap.call_args_list]
            self.assertNotIn('service_open_repeat', names, (menu, service, unsafe))

    def test_timeout_still_folds_when_the_window_never_opens(self):
        w, svc = self.worker(3)
        svc['at'] = time.time() - 121
        self.assertTrue(w.rta_dungeon_service_holds(svc, Observation('dungeon_home', REPEAT_HOME, {}), 100))
        w.world_cycle.finish_dungeon_service.assert_called_once()
        self.assertFalse(w.paused.is_set())

    def test_empty_repeat_window_is_closed_not_paused(self):
        # 2026-12-07 10:24 옥절: '연속전투' opened an empty world-tab window (dungeon_world) -> 120 s -> paused.
        for n in (1, 2, 3):
            w, svc = self.worker(n, open_repeat_taps=1)
            self.assertTrue(w.rta_dungeon_service_holds(svc, Observation('dungeon_world', {'raid_available': True}, {}), 100))
            self.assertEqual(svc['phase'], 'canceling')
            self.assertFalse(w.paused.is_set())
            w.activity.point = Mock(return_value=[900, 40])
            w.rta_dungeon_service_holds(svc, Observation('dungeon_world', {'raid_available': True}, {}), 101)
            self.assertEqual(w.arena_cycle.tap.call_args.args[1], 'close_repeat_world')
            self.assertEqual(svc['phase'], 'folding')

    def test_empty_window_without_our_tap_is_left_alone(self):
        w, svc = self.worker(2)
        w.rta_dungeon_service_holds(svc, Observation('dungeon_world', {'raid_available': True}, {}), 100)
        self.assertEqual(svc['phase'], 'opening')

    def test_restored_timed_out_service_on_the_window_folds(self):
        # 10:31:13 옥절: restart restored phase 'opening' (at 10:24) on the same window -> timed out at once -> paused.
        w, svc = self.worker(2)
        svc['at'] = time.time() - 400
        self.assertTrue(w.rta_dungeon_service_holds(svc, Observation('dungeon_world', {'raid_available': True}, {}), 100))
        self.assertEqual((svc['phase'], svc.get('timeout_fold')), ('canceling', True))
        self.assertFalse(w.paused.is_set())


if __name__ == '__main__':
    unittest.main()
