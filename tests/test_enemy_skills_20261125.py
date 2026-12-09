"""Design 24 stage 5: enemy skill cooldowns from the knowledge base, threat once observed."""
import unittest

from rta_local.enemy_skills import EnemySkills, skills_of
from rta_local.policy import kill_order
from swmanager.skill_catalog import UnitState


class Cooldowns(unittest.TestCase):
    def test_knowledge_base_knows_every_skill(self):
        slots = [s['slot'] for s in skills_of('25313')]          # Oliver
        self.assertEqual(slots, [1, 2, 3])
        self.assertEqual(next(s['cooldown'] for s in skills_of('25313') if s['slot'] == 3), 5)

    def test_used_skill_counts_down_and_loads_again(self):
        es = EnemySkills(); es.reset('m'); es.bind('u', '25313')
        self.assertFalse(es.loaded('u'))                           # nothing observed yet
        es.used('u', 3)
        self.assertNotIn(3, [s['slot'] for s in es.ready('u')])
        for _ in range(5):
            es.enemy_turn('u')
        self.assertIn(3, [s['slot'] for s in es.ready('u')])

    def test_loaded_enemy_moves_up_one_class(self):
        a = UnitState(id='e0', hp=.6, buffs={'loaded'}, uid='e0')
        b = UnitState(id='e1', hp=.5, uid='e1')
        self.assertEqual(kill_order([a, b])[0].id, 'e0')


if __name__ == '__main__':
    unittest.main()
