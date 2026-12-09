"""2026-11-30 (user: 밧줄 10% 미만): a verified planning frame younger than fast_age is the skill/target check frame."""
import unittest
from unittest.mock import Mock
from swmanager.world_arena_runtime import GuardedDispatcher
from swmanager.world_arena import Action


def frame(**k):
    f = {'account': 'account1', 'match_id': 'm', 'stage': 'turn', 'stage_id': 'turn:1', 'verified': True,
         'captured_at': 100., 'actor_id': 'actor:a', 'own_turn': True, 'selected_skill': 2,
         'controls': {'skill': {'2': (800, 500)}, 'target': {'enemy:0': (600, 300)}},
         'valid_skill_targets': {'1': ['enemy:0']}, 'ready_skills': {'1': True}}
    f.update(k)
    return f


class FastDispatch(unittest.TestCase):
    def guard(self, now, fast_age):
        capture = Mock(return_value=frame(captured_at=now))
        tap = Mock(return_value=True)
        g = GuardedDispatcher(capture, tap, lambda: now, lambda: False)
        g.fast_age = fast_age
        return g, capture, tap

    def test_young_planned_frame_skips_second_capture(self):
        g, capture, tap = self.guard(100.2, .3)
        g(Action('skill', 2, 'm:turn:1:skill'), frame())
        capture.assert_not_called()
        self.assertEqual(getattr(g, 'fast_dispatches', 0), 1)

    def test_old_planned_frame_still_captures(self):
        g, capture, tap = self.guard(100.5, .3)
        g(Action('skill', 2, 'm:turn:1:skill'), frame())
        capture.assert_called_once()

    def test_disabled_by_default(self):
        g, capture, tap = self.guard(100.1, 0)
        g(Action('skill', 2, 'm:turn:1:skill'), frame())
        capture.assert_called_once()

    def test_draft_actions_always_capture(self):
        g, capture, tap = self.guard(100.1, .3)
        g(Action('pick', 'x', 'm:pick'), frame(stage='pick', stage_id='pick:0'))
        capture.assert_called_once()

    def test_no_input_frame_falls_back_to_capture_20261130_1735(self):
        # 다에 49a9ec77: a passive capture cleared the device input frame -> windows_fresh_capture_required x24
        g, capture, tap = self.guard(100.2, .3)
        g.input_ready = lambda: False
        g(Action('skill', 2, 'm:turn:1:skill'), frame())
        capture.assert_called_once()
        self.assertEqual(getattr(g, 'fast_dispatches', 0), 0)

    def test_input_frame_present_keeps_fast_path(self):
        g, capture, tap = self.guard(100.2, .3)
        g.input_ready = lambda: True
        g(Action('skill', 2, 'm:turn:1:skill'), frame())
        capture.assert_not_called()


if __name__ == '__main__':
    unittest.main()
