"""2026-11-27 20:30 옥절 28th (ae681aff): 볼베르크 stayed ~10% above the focused 손행자 for 12 turns but the 20%
focus tolerance never let the target move. A challenger better by 5% on 2 consecutive own turns takes the focus;
a one-turn threat swing (08:48 rule) still does not."""
import unittest
from unittest.mock import patch

from rta_local.policy import focus_target_order
from swmanager.skill_catalog import UnitState


def unit(uid, hp=.99):
    return UnitState(uid, hp, uid=uid)


class FocusSwitch(unittest.TestCase):
    def run_turns(self, threats_per_turn, focus='wind_mk'):
        context = {'target_uid': focus, 'switch': {}}
        picks = []
        for turn, threats in enumerate(threats_per_turn, 1):
            with patch('rta_local.policy.danger', side_effect=lambda u, t=threats: t[u.uid]):
                for _frame in range(3):                       # several frames per own turn count once
                    order = focus_target_order([unit('wind_mk'), unit('water_le')], {**context, 'turn': 'turn:%d' % turn})
                picks.append(order[0].uid)
            if order[0].uid != context['target_uid']:        # the dispatched target becomes the focus
                context = {'target_uid': order[0].uid, 'switch': {}}
        return picks

    def test_persistent_10_percent_lead_takes_the_focus_on_the_second_turn(self):
        picks = self.run_turns([{'wind_mk': 43.27, 'water_le': 47.47}] * 4)
        self.assertEqual(picks, ['wind_mk', 'water_le', 'water_le', 'water_le'])

    def test_one_turn_swings_keep_the_focus(self):
        swing = [{'wind_mk': 43.27, 'water_le': 47.47}, {'wind_mk': 46.27, 'water_le': 45.67}] * 3
        self.assertEqual(set(self.run_turns(swing)), {'wind_mk'})

    def test_small_noise_below_margin_keeps_the_focus(self):
        self.assertEqual(set(self.run_turns([{'wind_mk': 43.27, 'water_le': 44.5}] * 5)), {'wind_mk'})

    def test_clear_20_percent_lead_switches_at_once(self):
        self.assertEqual(self.run_turns([{'wind_mk': 36.82, 'water_le': 47.47}])[0], 'water_le')

    def test_without_turn_or_state_the_old_rule_applies(self):
        with patch('rta_local.policy.danger', side_effect=lambda u: {'wind_mk': 43.27, 'water_le': 47.47}[u.uid]):
            order = focus_target_order([unit('wind_mk'), unit('water_le')], {'target_uid': 'wind_mk'})
        self.assertEqual(order[0].uid, 'wind_mk')


if __name__ == '__main__':
    unittest.main()
