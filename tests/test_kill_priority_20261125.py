"""Design 26: default kill priority + cooldown rounds with violent / extra turns (2026-11-25)."""
import json
import unittest
from pathlib import Path
from unittest import mock

from rta_local import threat as T
from rta_local import weights

ROOT = Path(__file__).resolve().parents[1]
OLIVER, VANESSA = '25313', '13812'


def enabled(on=True, **extra):
    real = weights.w

    def fake(path, default=None):
        if path == 'kill_priority.enabled':
            return on
        if path in extra:
            return extra[path]
        return real(path, default)
    return mock.patch.object(T, 'w', side_effect=fake)


class KillPriorityTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kp = json.loads((ROOT / 'data-reference/kill-priority.json').read_text(encoding='utf8'))['monsters']

    def test_parts_sum_and_range(self):
        for cid, e in self.kp.items():
            self.assertTrue(0 <= e['base'] <= 100, cid)
            self.assertAlmostEqual(min(100, sum(e['parts'].values())), e['base'], delta=0.3)

    def test_dealer_and_reviver_rank_high(self):
        focus = sorted((e for e in self.kp.values() if e['wa_focus']), key=lambda e: -e['base'])
        top = {e['name'] for e in focus[:int(len(focus) * .4)]}
        self.assertIn('Vanessa', top)          # reviver
        self.assertIn('Oliver', top)           # S+ dealer

    def test_no_homunculus(self):
        self.assertFalse([e for e in self.kp.values() if 'Homunculus' in (e['name'] or '')])


class ViolentRounds(unittest.TestCase):
    def setUp(self):
        T.kill_priority.cache_clear()

    def state(self, p_violent, cid=OLIVER):
        e = T.EnemyState('e0', cid)
        entry = dict(T.kill_priority().get(cid) or {}, p_violent=p_violent, extra_turn_skills=[])
        patch = mock.patch.object(T, 'kill_priority', return_value={cid: entry})
        patch.start()
        self.addCleanup(patch.stop)
        return e

    def test_disabled_uses_old_base(self):
        with enabled(False):
            self.assertIn(T.base_danger(OLIVER), (20.0, 24.0, 32.0, 40.0) + tuple(
                float(x) for x in (T.knowledge()[2].get(OLIVER) or {}).get('danger', 0) and
                [(T.knowledge()[2][OLIVER]['danger'])] or []))
        with enabled(True):
            kp = T.kill_priority()[OLIVER]['base']
            self.assertAlmostEqual(T.base_danger(OLIVER), 15 + 0.35 * kp, places=1)

    def test_round_ready_no_violent(self):
        e = self.state(0.0)
        main = next(s for s in T.active_skills(OLIVER) if s['main'])
        e.used(main['slot'])
        e.cd_left[main['slot']] = 2
        self.assertEqual(e.round_ready(main), 0.0)
        e.took_turn()
        self.assertEqual(e.round_ready(main), 1.0)       # usable on its next action

    def test_violent_can_tick_cooldown_twice(self):
        e = self.state(0.8 * 0.22)
        main = next(s for s in T.active_skills(OLIVER) if s['main'])
        e.cd_left[main['slot']] = 2
        self.assertAlmostEqual(e.round_ready(main), 0.176, places=3)
        e.cd_left[main['slot']] = 3
        self.assertAlmostEqual(e.round_ready(main), 0.176 ** 2, places=3)
        with enabled(True, **{'violent.chain': False}):
            self.assertEqual(e.round_ready(main), 0.0)

    def test_observed_extra_turns_raise_p(self):
        e = self.state(0.05)
        p0 = e.p_x()
        e.took_turn(); e.took_turn(); e.took_turn()
        self.assertEqual(e.p_x(), p0)                    # normal turns never lower it
        e.took_turn(extra=True); e.took_turn(extra=True)
        self.assertGreater(e.p_x(), p0)
        self.assertLessEqual(e.p_x(), 0.6)

    def test_threat_rises_with_violent_and_cooldown_progress(self):
        with enabled(True):
            calm, wild = self.state(0.0), T.EnemyState('e1', OLIVER)
            main = next(s for s in T.active_skills(OLIVER) if s['main'])
            calm.used(main['slot'])
            low = T.threat(calm)
            calm.took_turn()
            self.assertGreaterEqual(T.threat(calm), low)  # cooldown ticking raises threat
            self.assertGreater(T.base_danger(OLIVER), 15)

    def test_enabled_rise_is_monotonic_and_full_one_turn_early(self):
        with enabled(True):
            e = T.EnemyState('e0', OLIVER)
            full = T.threat(e)
            main = next(s for s in T.active_skills(OLIVER) if s['main'])
            e.used(main['slot'])
            values = [T.threat(e)]
            for _ in range(main['cooldown']):
                e.took_turn()
                values.append(T.threat(e))
            self.assertLess(values[0], full)
            self.assertEqual(values, sorted(values))
            self.assertAlmostEqual(values[-2], full, places=2)   # cd_left 1: usable on its next action

    def test_unknown_enemy_uses_draft_average(self):
        with enabled(True):
            avg = T.threat(T.EnemyState('e0', None), draft_cids=[OLIVER, VANESSA])
            self.assertAlmostEqual(avg, (T.base_danger(OLIVER) + T.base_danger(VANESSA)) / 2, places=1)
        with enabled(False):
            self.assertEqual(T.threat(T.EnemyState('e0', None), draft_cids=[OLIVER]), T.NEUTRAL_BASE)

    def test_kill_chain_bonus_when_we_are_low(self):
        with enabled(True):
            e = T.EnemyState('e0', VANESSA)
            if T.kill_priority().get(VANESSA, {}).get('kill_chain_slots'):
                self.assertGreater(T.threat(e, our_low_hp=1), T.threat(e, our_low_hp=0))


if __name__ == '__main__':
    unittest.main()


class LiveThreatKillOrder(unittest.TestCase):
    """User 2026-11-25 23:3x: '20 40 20 20 이 있다면 40을안치고 20을 치는경우가 많음'."""

    def unit(self, uid, hp, cid=None, **kw):
        from swmanager.skill_catalog import UnitState
        return UnitState(id=uid, hp=hp, com2us_id=cid, **kw)

    def test_identified_threat_beats_lower_hp_unidentified(self):
        from rta_local import policy as P
        with enabled(True):
            woosa = self.unit('e1', .9, '18611')                    # screen ~43 (S)
            others = [self.unit('e0', .5), self.unit('e2', .6), self.unit('e3', .7)]   # 20 each
            self.assertEqual(P.kill_order(others + [woosa])[0].id, 'e1')
            # defense break lifts an unidentified 20 only to A, still below the S enemy
            broken = self.unit('e4', .8, debuffs={'defense_break'})
            self.assertEqual(P.kill_order([broken, woosa])[0].id, 'e1')

    def test_finish_rule_still_first(self):
        from rta_local import policy as P
        with enabled(True):
            woosa = self.unit('e1', .9, '18611')
            dying = self.unit('e0', .2)
            self.assertEqual(P.kill_order([woosa, dying])[0].id, 'e0')

    def test_s_plus_before_s_regardless_of_hp(self):
        from rta_local import policy as P
        with enabled(True):
            oliver = self.unit('e1', .8, '25313')                   # dealer ~69 (S+)
            woosa = self.unit('e0', .55, '18611')                   # support ~34 (S)
            self.assertEqual([u.id for u in P.kill_order([woosa, oliver])], ['e1', 'e0'])

    def test_rune_built_dealer_beats_support_reviver(self):
        # User 2026-11-26: Zeratu (dealer by usage, damage in his passive) above Vanessa (HP-built support).
        from rta_local import policy as P
        with enabled(True):
            zeratu = self.unit('e0', .9, '14615')
            vanessa = self.unit('e1', .9, '13812')
            self.assertGreater(P.danger(zeratu), P.danger(vanessa))


class TotemSkill(unittest.TestCase):
    """User 2026-11-25: '토템류는 0번 … 반짝거려도 사용한적이없음. 오류임'."""

    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner, UnitState
        cls.U = UnitState
        cls.pl = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def units(self):
        actor = self.U(id='ally:0', hp=.9)
        return actor, [actor, self.U(id='ally:1', hp=.5)], [self.U(id='enemy:0', hp=.8), self.U(id='enemy:1', hp=.6)]

    def test_ready_totem_is_used(self):
        actor, allies, enemies = self.units()
        for cid in ('25614', '25615', '25613'):           # Ella (allies), Maya (enemy), Riley
            ids = self.pl.monsters[cid]['active_skill_ids']
            d = self.pl.choose(cid, actor, allies, enemies, {i: True for i in ids})
            self.assertEqual(d.slot, 4, cid)

    def test_unready_totem_is_not_used_and_forms_stay_blocked(self):
        actor, allies, enemies = self.units()
        ids = self.pl.monsters['25614']['active_skill_ids']
        d = self.pl.choose('25614', actor, allies, enemies, {i: self.pl.skills[str(i)]['slot'] != 4 for i in ids})
        self.assertNotEqual(d.slot, 4)
        ids = self.pl.monsters['21514']['active_skill_ids']                 # Eleanor transformation
        d = self.pl.choose('21514', actor, allies, enemies, {i: True for i in ids})
        self.assertNotEqual(d.slot, 4)
