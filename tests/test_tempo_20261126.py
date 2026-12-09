"""Design 25 §15.3 (2026-11-26): enemy control kits (gauge absorb / decrease, freeze / stun / sleep,
cooldown increase, defense break) and our controlled units in the power balance and the threat.
User: "물드가 광역기 써서 우리팀이 다 빙결 … 파워밸런스가 구현되어야" / "쿨타임을밀거나 행동불능
방어력약화를거는 몬스터도 사실 파워밸런스에 반영해줘야하거든"."""
import unittest

from rta_local.power import availability_of, side_scores
from rta_local.tempo import applied_bonus, parse, tempo_skills
from rta_local.threat import EnemyState, threat

ERESHION = '30713'      # 2: 용의 숨결 — AoE 2 hits, absorbs 10% attack gauge per hit (7th match, b8164cfd)
KRAKDON = '11112'       # 3: AoE gauge -50%, 2: stun


class Parse(unittest.TestCase):
    def test_ereshion_breath_absorbs_gauge_on_every_hit(self):
        s = {e['slot']: e for e in tempo_skills(ERESHION)}
        self.assertIn('gauge_absorb', s[2]['kinds'])
        self.assertAlmostEqual(s[2]['loss'], 0.2)          # 10% x 2 hits, the 40% chance is for unrecoverable

    def test_chance_and_single_target(self):
        p = parse({'slot': 1, 'hits': 1, 'aoe': False,
                   'text_ko': '적을 후려쳐 50% 확률로 공격 게이지를 25% 감소시킵니다.'})
        self.assertAlmostEqual(p['loss'], 0.25 * .5 * .25, places=3)

    def test_aoe_stun_and_cooldown_increase(self):
        p = parse({'slot': 3, 'hits': 1, 'aoe': True,
                   'text_ko': '모든 적에게 피해를 주고, 적들의 스킬 쿨타임을 1 턴씩 증가시킵니다. 50% 확률로 기절시킵니다.'})
        self.assertIn('cd_up', p['kinds'])
        self.assertIn('stun', p['kinds'])

    def test_own_gauge_gain_is_not_control(self):
        self.assertIsNone(parse({'slot': 2, 'hits': 1, 'aoe': False,
                                 'text_ko': '자신의 공격 게이지를 30% 증가시킵니다.'}))


class Power(unittest.TestCase):
    def test_longer_freeze_loses_more(self):
        self.assertAlmostEqual(availability_of(['freeze'], {'freeze': 1}), 0.3)
        self.assertLess(availability_of(['freeze'], {'freeze': 2}), availability_of(['freeze'], {'freeze': 1}))

    def test_ready_control_kit_lowers_our_power_and_names_the_cause(self):
        allies = [{'hp': .9}] * 4
        plain = side_scores(allies, [{'cid': '99999', 'hp': 1, 'threat': 30}], [], {})
        ready = side_scores(allies, [{'cid': KRAKDON, 'hp': 1, 'threat': 30}], [], {})
        self.assertLess(ready['ours'], plain['ours'])
        self.assertTrue(any('크라크돈' in c for c in ready['causes']))

    def test_used_skill_on_cooldown_weighs_less(self):
        allies = [{'hp': .9}] * 4
        ready = side_scores(allies, [{'cid': KRAKDON, 'hp': 1, 'threat': 30}], [], {})
        used = side_scores(allies, [{'cid': KRAKDON, 'hp': 1, 'threat': 30, 'ready': {'2': .15, '3': .15}}], [], {})
        self.assertGreater(used['ours'], ready['ours'])

    def test_frozen_team_shows_as_cause(self):
        pw = side_scores([{'hp': .9, 'debuffs': ['freeze']}] * 3 + [{'hp': .9}], [], [], {})
        self.assertIn('아군 빙결 3', pw['causes'])


class Threat(unittest.TestCase):
    def test_enemy_whose_kit_froze_us_is_more_dangerous(self):
        st = EnemyState('u0', KRAKDON)
        self.assertGreater(applied_bonus(KRAKDON, {'stun': 3}), 0)
        self.assertEqual(applied_bonus(KRAKDON, {'freeze': 3}), 0)
        self.assertGreater(threat(st, ally_statuses={'stun': 3}), threat(st))


if __name__ == '__main__':
    unittest.main()
