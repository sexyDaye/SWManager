"""Special League 20-star monsters: skill use checked before the league (design 43 §6, 2026-12-14).

User: "너가 리스트줬던 모든몬스터들 스킬 사용방법에대해서 미리 테스트진행해요. 엔진에서 바로바로 쓸수있게해놔".
The list = every natural 2-4 star monster of the S35 20-star league table (data-reference/special-league/
s35sl-lucksack.json, 34 monsters; the recommendation report picks from these). For each one:
  1. data: catalog entry, every skill icon file, Korean skill text + rules, no active skill statically blocked;
  2. panel: a frame showing its own icons (also with skills 2/3 on cooldown) names it as the actor even when a
     same-family monster with shared artwork is on the team, and reads the ready skills;
  3. planner: with every skill ready it takes its best active skill (3 before 2 before 1) on the right side, the
     revive waits for a fallen ally, damage cooldowns skip an invincible enemy, silence leaves skill 1.
Read-only: no runtime file is written.
"""
import json
import math
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / 'data-reference/swarfarm/icons/skills'


def low_star_monsters():
    sl = json.loads((ROOT / 'data-reference/special-league/s35sl-lucksack.json').read_text(encoding='utf8'))['monsters']
    # The table now holds every monster (714, design 43 §7); the checked list stays the 75 most picked.
    return {k: v['ko'] for k, v in sorted(sl.items(), key=lambda kv: kv[1]['rank'])
            if v['stars'] <= 4 and v['rank'] <= 75}


class SpecialLeagueSkills(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.low = low_star_monsters()
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.skills = cls.planner.skills

    def actives(self, mid):
        return [self.skills[str(s)] for s in self.planner.monsters[mid]['active_skill_ids']]

    # 1. data --------------------------------------------------------------------------------------
    def test_list_is_the_34_low_star_monsters(self):
        self.assertEqual(len(self.low), 34)
        self.assertIn('12135', self.low)   # dark Seren
        self.assertIn('21314', self.low)   # Tablo

    def test_every_skill_has_data_and_an_icon_and_nothing_is_blocked(self):
        ko = json.loads((ROOT / 'data-reference/skill-kb-ko.json').read_text(encoding='utf8'))['monsters']
        rules = json.loads((ROOT / 'data-reference/skill-rules.json').read_text(encoding='utf8'))['monsters']
        problems = []
        for mid, name in self.low.items():
            m = self.planner.monsters.get(mid)
            if not m:
                problems.append((name, 'catalog'))
                continue
            for sid in m['skill_ids']:
                if not (ICONS / self.skills[str(sid)]['icon_filename']).exists():
                    problems.append((name, 'icon', sid))
            for sid in m['active_skill_ids']:
                why = self.planner.static_block(mid, sid)
                if why:
                    problems.append((name, why, sid))
            texts = [s for s in (ko.get(mid) or {}).get('skills', []) if s.get('text_ko')]
            if len(texts) < len(m['skill_ids']):
                problems.append((name, 'korean_text', len(texts)))
            if mid not in rules:
                problems.append((name, 'skill_rules'))
        self.assertEqual(problems, [])

    def test_seren_rules_from_the_added_korean_text(self):
        r = json.loads((ROOT / 'data-reference/skill-rules.json').read_text(encoding='utf8'))['monsters']['12135']['skills']
        self.assertEqual(r['2']['core'], 'damage')
        self.assertIn('invincible', r['2']['counters'])          # S2 removes buffs
        self.assertEqual(r['3']['blocked'], ['invincible', 'defend'])

    def test_dark_miho_chain_attack_is_an_attack(self):
        self.assertIs(self.skills['2357']['damage'], True)
        self.assertIn('attack', self.skills['2357']['roles'])

    # 2. panel -------------------------------------------------------------------------------------
    def frame(self, mid, cooldown=()):
        import numpy as np
        from PIL import Image
        from swmanager.world_arena_screen import SKILL_BOXES
        im = np.zeros((562, 1000, 3), np.uint8)
        for sid in self.planner.monsters[mid]['skill_ids']:
            s = self.skills[str(sid)]
            if s['slot'] not in (1, 2, 3):
                continue
            x1, y1, x2, y2 = SKILL_BOXES[s['slot'] - 1]
            icon = np.asarray(Image.open(ICONS / s['icon_filename']).convert('RGB').resize((x2 - x1, y2 - y1)), np.float32)
            if s['slot'] in cooldown:
                icon = icon * .37                                  # cooldown icons are dimmed (gain .35-.38)
            im[y1:y2, x1:x2] = icon.astype(np.uint8)
        return im

    def team(self, mid):
        family = [k for k in self.low if k[:3] == mid[:3] and k != mid]   # shared artwork (시스루·칼린·세렌 …)
        team = [mid] + family
        return team + [k for k in self.low if k not in team][:5 - len(team)]

    def test_panel_names_the_actor_and_its_ready_skills(self):
        from swmanager.world_arena_screen import SkillPanel
        panel = SkillPanel(self.planner.catalog, ICONS, list(self.low))
        wrong = []
        for mid, name in self.low.items():
            panel.monster_ids = self.team(mid)
            r = panel.describe(self.frame(mid))
            ready = {s['id'] for s in self.actives(mid)}
            if not r.get('verified') or r['actor_com2us_id'] != mid or any(r['ready_skills'].get(s) is not True for s in ready):
                wrong.append((name, r.get('reason') or r.get('actor_com2us_id'), r.get('ready_skills')))
        self.assertEqual(wrong, [])

    def test_panel_with_skills_2_and_3_on_cooldown(self):
        from swmanager.world_arena_screen import SkillPanel
        panel = SkillPanel(self.planner.catalog, ICONS, list(self.low))
        wrong = []
        for mid, name in self.low.items():
            panel.monster_ids = self.team(mid)
            r = panel.describe(self.frame(mid, cooldown=(2, 3)))
            if not r.get('verified') or r['actor_com2us_id'] != mid:
                wrong.append((name, r.get('reason') or r.get('actor_com2us_id')))
                continue
            for s in self.actives(mid):
                expected = s['slot'] == 1
                if r['ready_skills'].get(s['id']) is not expected:
                    wrong.append((name, s['slot'], r['ready_skills'].get(s['id'])))
        self.assertEqual(wrong, [])

    # 3. planner -----------------------------------------------------------------------------------
    def units(self, ally_hp=(1.0, 1.0, 1.0, 1.0), dead=False, invincible=None):
        from swmanager.skill_catalog import UnitState
        actor = UnitState('ally:0', hp=math.nan)
        allies = [actor] + [UnitState('ally:%d' % (i + 1), hp=h) for i, h in enumerate(ally_hp)]
        if dead:
            allies[-1].alive = False
            allies[-1].hp = 0.0
        enemies = [UnitState('enemy:%d' % i, hp=.8) for i in range(5)]
        if invincible is not None:
            enemies[invincible].buffs = {'Invincible'}
        return actor, allies, enemies

    def choose(self, mid, **kw):
        actor, allies, enemies = self.units(**{k: kw.pop(k) for k in ('ally_hp', 'dead', 'invincible') if k in kw})
        ready = {s['id']: True for s in self.actives(mid)}
        ready.update(kw.pop('ready', {}))
        return self.planner.choose(mid, actor, allies, enemies, ready, **kw), self.skills

    def test_best_skill_on_the_right_side(self):
        wrong = []
        for mid, name in self.low.items():
            d, _ = self.choose(mid, ally_hp=(.6, .9, 1.0, 1.0))
            usable = [s for s in self.actives(mid) if 'revive' not in s['roles']]   # nobody is down
            expect = max(usable, key=lambda s: s['slot'])
            if d is None or d.slot != expect['slot']:
                wrong.append((name, 'slot', d and d.slot, expect['slot']))
                continue
            side = self.skills[str(d.skill_id)]['target']
            if side == 'enemy' and not str(d.target_id).startswith('enemy:'):
                wrong.append((name, 'enemy target', d.target_id))
            if side == 'ally' and not str(d.target_id).startswith('ally:'):
                wrong.append((name, 'ally target', d.target_id))
            if side in ('self', 'allies') and d.target_id is not None:
                wrong.append((name, 'no target', d.target_id))
        self.assertEqual(wrong, [])

    def test_basic_attack_when_only_skill_1_is_ready(self):
        wrong = []
        for mid, name in self.low.items():
            off = {s['id']: False for s in self.actives(mid) if s['slot'] > 1}
            d, _ = self.choose(mid, ready=off)
            if d is None or d.slot != 1 or not str(d.target_id).startswith('enemy:'):
                wrong.append((name, d))
        self.assertEqual(wrong, [])

    def test_silence_leaves_skill_1(self):
        for mid in self.low:
            d, _ = self.choose(mid, silenced=True)
            self.assertEqual(d.slot, 1, self.low[mid])

    def test_damage_cooldowns_skip_an_invincible_enemy(self):
        wrong = []
        for mid, name in self.low.items():
            d, skills = self.choose(mid, invincible=0)
            s = skills[str(d.skill_id)]
            if s['target'] == 'enemy' and s['damage'] and d.slot > 1 and d.target_id == 'enemy:0':
                strip = any(e['role'] == 'strip' and not e['self'] for e in s['effects'])
                if not strip:
                    wrong.append((name, d.slot))
        self.assertEqual(wrong, [])

    def test_theomars_revive_waits_for_a_fallen_ally(self):
        d, _ = self.choose('10914')
        self.assertEqual(d.slot, 2)                                # nobody down: attack-bar skill
        d, _ = self.choose('10914', dead=True)
        self.assertEqual((d.slot, d.target_id), (3, 'ally:4'))     # revive the fallen ally

    def test_healers_heal_the_hurt_ally(self):
        # Fran S2 / Konamiya S3 / Lulu S2 with skill 3 on cooldown: the single-target heal goes to the lowest ally.
        d, _ = self.choose('19114', ally_hp=(.3, 1.0, 1.0, 1.0), ready={392: False})
        self.assertEqual((d.slot, d.target_id), (2, 'ally:1'))
        d, _ = self.choose('13231', ally_hp=(1.0, .25, 1.0, 1.0), ready={2994: False})
        self.assertEqual((d.slot, d.target_id), (2, 'ally:2'))


if __name__ == '__main__':
    unittest.main()
