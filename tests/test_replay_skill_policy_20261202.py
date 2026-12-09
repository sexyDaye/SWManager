"""Design 34 B2 (2026-12-02): skill choice steered by what 심판자3 players use in the same ready state."""
import unittest
from pathlib import Path
from unittest import mock

from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena import catalog_decision
from rta_local.policy import LocalController
from rta_local import replay_policy

ROOT = Path(__file__).resolve().parents[1]


def frame(actor, ready):
    return {'account': 'account2', 'stage': 'turn', 'verified': True, 'match_id': 'm1', 'stage_id': 'turn:3',
            'actor_com2us_id': actor, 'monster_identity_verified': True, 'combat_state_verified': True,
            'actor_state': {'id': 'ally:0', 'hp': 1.0}, 'allies': [{'id': 'ally:0', 'hp': 1.0}, {'id': 'ally:1', 'hp': 1.0}],
            'enemies': [{'id': 'enemy:0', 'hp': .8}, {'id': 'enemy:1', 'hp': 1.0}], 'ready_skills': ready}


class ReplaySkillPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def controller(self):
        c = LocalController.__new__(LocalController)
        c.planner, c.data, c.account = self.planner, {}, 'account2'
        return c

    def test_learned_slot_is_kept_alone(self):
        pol = {'by_state': {'15713|1,2,3': {'2': 9, '3': 2, '1': 1}}, 'by_actor': {}}
        with mock.patch.object(replay_policy, '_skill', return_value=pol):
            f = self.controller().steer_skill_from_replays(frame('15713', {1158: True, 1164: True, 1168: True}))
        self.assertEqual({k for k, v in f['ready_skills'].items() if v}, {1164})
        self.assertEqual(catalog_decision(self.planner, f).skill_id, 1164)

    def test_no_data_or_not_ready_leaves_the_engine_choice(self):
        ready = {1158: True, 1164: False, 1168: True}
        pol = {'by_state': {'15713|1,3': {'2': 9}}, 'by_actor': {}}
        with mock.patch.object(replay_policy, '_skill', return_value=pol):
            f = self.controller().steer_skill_from_replays(frame('15713', ready))
        self.assertEqual(f['ready_skills'], ready)
        with mock.patch.object(replay_policy, '_skill', return_value={}):
            f = self.controller().steer_skill_from_replays(frame('15713', {1158: True, 1164: True}))
        self.assertEqual(f['ready_skills'], {1158: True, 1164: True})

    def test_learned_skill_1_never_overrides_the_engine(self):
        # 2026-12-02 18:30 다에: 'most common = skill 1' held the big skills on 130 of 149 turns
        pol = {'by_state': {'15713|1,2,3': {'1': 9, '2': 2, '3': 1}}, 'by_actor': {}}
        ready = {1158: True, 1164: True, 1168: True}
        with mock.patch.object(replay_policy, '_skill', return_value=pol):
            f = self.controller().steer_skill_from_replays(frame('15713', ready))
        self.assertEqual(f['ready_skills'], ready)

    def test_all_enemies_invincible_holds_big_damage_skills(self):
        c = self.controller()
        f = frame('15713', {1158: True, 1164: True, 1168: True})
        f['enemies'] = [{'id': 'enemy:0', 'hp': .2, 'buffs': ['invincible']}, {'id': 'enemy:1', 'hp': 1.0, 'buffs': ['Invincible']}]
        out = c.hold_skills_when_all_protected(f)
        kept = {k for k, v in out['ready_skills'].items() if v is True}
        self.assertIn(1158, kept)                                   # skill 1 stays
        for sid in kept:
            sk = self.planner.skills[str(sid)]
            self.assertTrue(sk['slot'] == 1 or not sk.get('damage'))
        f['enemies'][1]['buffs'] = []                               # one enemy hittable: unchanged
        self.assertEqual(c.hold_skills_when_all_protected(f)['ready_skills'], f['ready_skills'])

    def test_switch_off(self):
        pol = {'by_state': {'15713|1,2,3': {'1': 9}}, 'by_actor': {}}
        with mock.patch.object(replay_policy, '_skill', return_value=pol), \
                mock.patch('rta_local.weights.w', side_effect=lambda p, d=None: False if p == 'battle.replay_skill_policy' else d):
            ready = {1158: True, 1164: True, 1168: True}
            f = self.controller().steer_skill_from_replays(frame('15713', ready))
        self.assertEqual(f['ready_skills'], ready)


if __name__ == '__main__':
    unittest.main()
