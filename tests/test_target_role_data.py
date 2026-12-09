import json
import unittest
from pathlib import Path

DATA=json.loads((Path(__file__).resolve().parents[1]/'evidence/focus-fire-20261105/catalog-target-traits.json').read_text('utf8'))
MONSTERS=DATA['monsters']


class RoleEvidence(unittest.TestCase):
    def test_all_owned_favorites_have_complete_source_backed_entries(self):
        self.assertEqual(len(DATA['owned']['account1']),18)
        self.assertEqual(len(DATA['owned']['account2']),34)
        for ids in DATA['owned'].values():
            for identity in ids:
                row=MONSTERS[identity]
                self.assertTrue(row['skill_evidence'])
                evidence_ids={s['id'] for s in row['skill_evidence']}
                for ids in row['trait_skill_ids'].values():
                    self.assertTrue(set(ids).issubset(evidence_ids))

    def test_taor_is_a_base_fragile_damage_prior_with_actual_damage_skills(self):
        taor=MONSTERS['14611']
        self.assertEqual((taor['name'],taor['element']),('Taor','Water'))
        self.assertEqual(taor['base_stats']['base_hp'],9885)
        self.assertEqual(taor['base_stats']['base_defense'],571)
        self.assertEqual(taor['fragile_dps_prior'],1.0)
        self.assertEqual(taor['damage_threat'],1.0)
        self.assertFalse(taor['anti_attack_mechanic_present'])
        self.assertEqual(taor['trait_skill_ids']['damage_threat'],[1061,1065])

    def test_protected_or_reactive_damage_units_are_not_called_fragile(self):
        expectations={'16612':'single_hit_damage_cap','13811':'passive_damage_reduction',
                      '16615':'ally_critical_hit_atb_reaction','24512':'self_hit_glancing_reaction',
                      '14714':'fatal_survival','16813':'counter_when_ally_attacked'}
        for identity,flag in expectations.items():
            row=MONSTERS[identity]
            self.assertEqual(row['fragile_dps_prior'],0.0,identity)
            self.assertTrue(row['traits'][flag],identity)
            self.assertTrue(row['trait_skill_ids'][flag],identity)
        self.assertFalse(MONSTERS['16612']['traits']['self_hit_glancing_reaction'])
        self.assertTrue(MONSTERS['23115']['traits']['self_revive'])
        self.assertEqual(MONSTERS['23115']['fragile_dps_prior'],0.0)

    def test_partial_low_star_base_stats_do_not_enter_six_star_fragility_comparison(self):
        griffon=MONSTERS['11501']
        self.assertIsNone(griffon['base_hp_percentile'])
        self.assertIsNone(griffon['base_defense_percentile'])
        self.assertEqual(griffon['fragile_dps_prior'],0.0)
        self.assertNotEqual(griffon['name'],MONSTERS['14611']['name'])

    def test_all_priors_are_bounded_and_contain_no_live_stat_claim(self):
        for identity,row in MONSTERS.items():
            self.assertIn(row['fragile_dps_prior'],(0.0,1.0))
            self.assertIn(row['damage_threat'],(0.0,1.0))
            self.assertNotIn('actual_hp',row)
            self.assertNotIn('runes',row)
        self.assertIn('identity', ' '.join(DATA['limitations']))


if __name__=='__main__':unittest.main()
