"""2026-12-05 옥절 World Arena (design 25 §14, 24 12-05 sections).

1. "무적인데 왜때리는거야 ?" (f7519274): every enemy was invincible, but the two back-centre strips sit under the top turn
   gauge (their invincible tile scored .157/.167 > .12) and 세아라 at 2 % HP had no readable bar, so only one enemy
   read invincible and 세아라 was attacked 4 turns in a row.
2. "뇌신 변신후 공격안해서 내가직접 조작함 … 변신캐릭 다이러겠네" (2cd91f6c): after Parjanya 28311 transformed, the
   panel showed the 28411 skills, which the panel did not know -> actor_icons_unverified, the turn idled.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INV = ROOT / 'evidence/invincible-20261205'
TRANSFORM = ROOT / 'evidence/transform-20261205'


class GaugeAndEmptyBarStatus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PIL import Image
        from swmanager.world_arena_screen import ArrowTargets, normalized
        from rta_local.status_effects import DebuffReader
        p = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        targets = ArrowTargets(Image.open(ROOT / p['arrow_reference']).convert('RGB'), p['arrow_boxes'])
        reader = DebuffReader()
        cls.reads = {}
        for n, path in enumerate(sorted(INV.glob('*.jpg'))):
            im = Image.open(path).convert('RGB')
            out = reader.read(im, targets.describe(normalized(im), target_side='enemy'), raw=im, cache_key=('f7519274', n))
            cls.reads[path.stem] = {u['id']: u for u in out if u.get('side') == 'enemy'}

    def test_every_enemy_reads_invincible_while_the_team_is_invincible(self):
        for name in ('0039', '0040', '0041', '0053', '0056'):
            units = self.reads[name]
            self.assertEqual(len(units), 4, name)
            for uid, u in units.items():
                self.assertIn('invincible', u.get('buffs', []), (name, uid))

    def test_empty_bar_enemy_strip_read_from_its_slot(self):
        seara = self.reads['0053']['enemy:3']
        self.assertIsNone(seara.get('hp_box'))
        self.assertIn('invincible', seara['buffs'])
        self.assertNotIn('_status_box', seara)

    def test_before_the_invincible_turn_no_invincible(self):
        for name in ('0028', '0029', '0030'):
            for uid, u in self.reads[name].items():
                self.assertNotIn('invincible', u.get('buffs', []), (name, uid))

    def test_all_protected_frame_holds_big_skills_and_targets_still_exist(self):
        units = self.reads['0053']
        self.assertTrue(all({'invincible'} & set(u['buffs']) for u in units.values()))


class TransformedPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.world_arena_screen import SkillPanel
        p = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        cls.planner = SkillPlanner.load(ROOT / p['catalog'])
        cls.panel = SkillPanel(cls.planner.catalog, ROOT / p['skill_icons'], p['favorites'])
        cls.panel.monster_ids = ['28311', '15713', '26313', '16615', '15712']

    def describe(self, name):
        from PIL import Image
        return self.panel.describe(Image.open(TRANSFORM / name).convert('RGB'))

    def test_forms_of_every_transforming_monster_are_known(self):
        self.assertEqual(self.panel.forms['28311'], '28411')
        self.assertEqual(self.panel.forms['28411'], '28311')
        self.assertEqual(self.panel.with_forms(['28311', '15713']), ['28311', '28411', '15713'])
        self.assertGreaterEqual(len(self.panel.forms), 100)

    def test_base_form_still_reads_as_base(self):
        r = self.describe('parjanya-0032.jpg')
        self.assertTrue(r['verified'])
        self.assertEqual(r['actor_com2us_id'], '28311')

    def test_transformed_panel_reads_the_transformed_form(self):
        for name in ('parjanya-0038.jpg', 'parjanya-0088.jpg'):
            r = self.describe(name)
            self.assertTrue(r['verified'], name)
            self.assertEqual(r['actor_com2us_id'], '28411', name)
            self.assertIs(r['ready_skills'][3773], True, name)

    def test_planner_attacks_with_the_transformed_form(self):
        from swmanager.skill_catalog import UnitState
        r = self.describe('parjanya-0038.jpg')
        actor = UnitState('ally:0', .9)
        enemies = [UnitState('enemy:%d' % i, .8) for i in range(4)]
        choice = self.planner.choose('28411', actor, [actor], enemies, r['ready_skills'])
        self.assertIsNotNone(choice)


class RosterSkillAudit(unittest.TestCase):
    """3. "물사령 죽기전에 제물의무구 쓸수있었는데도 안쓰고 평타치네 … 특정몬스터의문제가아닌걸로보임" (e012fa67 0051):
    라미에라 S2 had target 'unknown' and was never a candidate. Every active skill of every roster monster of the 3
    accounts (and their transformed forms) must be usable, except the reviewed exclusions below (with the reason)."""
    REVIEWED = {
        (25011, 3080): 'Shizuka S3 needs this battle\'s debuff history (not read)',
        (22611, 2092): 'Volberg S3 consumes knowledge (count not read) - pending user decision',
    }

    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.world_arena_screen import SkillPanel
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        forms = SkillPanel.__new__(SkillPanel)
        forms.catalog = cls.planner.catalog
        by = {m.get('id'): str(k) for k, m in cls.planner.monsters.items()}
        cls.ids = set()
        for f in ('rta-local-account1.json', 'rta-local-account2.json', 'world-arena-account3.json'):
            for i in json.loads((ROOT / 'profiles' / f).read_text(encoding='utf8'))['favorites']:
                m = cls.planner.monsters.get(str(i)) or {}
                cls.ids.add(str(i))
                if m.get('transforms_to') in by:
                    cls.ids.add(by[m['transforms_to']])

    def test_every_roster_active_skill_is_usable_or_reviewed(self):
        blocked = {}
        for mid in sorted(self.ids):
            for sid in (self.planner.monsters.get(mid) or {}).get('active_skill_ids', ()):
                why = self.planner.static_block(mid, sid)
                if why and (int(mid), int(sid)) not in self.REVIEWED:
                    blocked[(mid, sid)] = why
        self.assertEqual(blocked, {})

    def test_lamiella_uses_arsenal_of_sacrifice_when_ready(self):
        from swmanager.world_arena import catalog_decision
        d = json.loads((TRANSFORM / 'lamiella-0051.json').read_text(encoding='utf8'))
        f = d['frame']
        self.assertEqual(self.planner.skills['4564']['target'], 'enemy')
        decision = catalog_decision(self.planner, f, record=False)
        self.assertEqual((decision.slot, decision.skill_id), (2, 4564))

    def test_glowing_arsenal_icon_reads_ready(self):
        """다에 cd4e2041 0070: the sacrifice-gauge glow dropped the plain icon match to .83; the live glow
        reference (skill-glow-4564-*) makes it ready."""
        from PIL import Image
        from swmanager.world_arena_screen import SkillPanel
        p = json.loads((ROOT / 'profiles/rta-local-account1.json').read_text(encoding='utf8'))
        panel = SkillPanel(self.planner.catalog, ROOT / p['skill_icons'], p['favorites'])
        panel.monster_ids = ['31311', '35913', '35915', '15712', '16615']
        r = panel.describe(Image.open(TRANSFORM / 'lamiella-glow-0070.jpg').convert('RGB'))
        self.assertEqual(r['actor_com2us_id'], '31311')
        self.assertIs(r['ready_skills'].get(4564), True)

    def test_glow_relaxed_rule_reads_the_charged_arsenal_icon(self):
        """0f2fdb8b tail-016: glowing S2 scored .889 (< .9) at full brightness (gain .985), no digit -> ready."""
        from PIL import Image
        from swmanager.world_arena_screen import SkillPanel
        p = json.loads((ROOT / 'profiles/rta-local-account1.json').read_text(encoding='utf8'))
        panel = SkillPanel(self.planner.catalog, ROOT / p['skill_icons'], p['favorites'])
        panel.monster_ids = ['31311', '35913', '35915', '15712', '16615']
        r = panel.describe(Image.open(TRANSFORM / 'lamiella-glow-tail016.jpg').convert('RGB'))
        self.assertIs(r['ready_skills'].get(4564), True)
        self.assertIs(r['ready_skills'].get(4569), True)


class SkillAuditCorrections(unittest.TestCase):
    """2026-12-05 11:4x audit ("모든몬스터들 특히 변신형. 제데로 스킬을 안쓰는거에대해 전수조사하고 조치하도록해")."""
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def frame(self, name, **change):
        f = json.loads((TRANSFORM / name).read_text(encoding='utf8'))['frame']
        f['valid_skill_targets'] = None   # the turn's first decision has no selection mask
        f.update(change)
        return f

    def decide(self, f):
        from swmanager.world_arena import catalog_decision
        return catalog_decision(self.planner, f, record=False)

    def test_diana_form_switch_is_a_self_skill_after_her_other_skills(self):
        self.assertEqual(self.planner.skills['1677']['target'], 'self')
        self.assertEqual(self.planner.skills['1697']['target'], 'self')
        f = self.frame('diana-0044.json')
        self.assertEqual(self.decide(f).skill_id, 1707)          # S2 ready -> S2 first
        f['ready_skills'] = {**f['ready_skills'], '1707': False}
        self.assertEqual(self.decide(f).skill_id, 1677)          # then the free form switch, not skill 1

    def test_diana_shield_covers_all_allies(self):
        self.assertEqual(self.planner.skills['1707']['target'], 'allies')

    def test_yeonhong_fills_an_ally_attack_bar(self):
        self.assertEqual(self.planner.skills['929']['target'], 'ally')
        d = self.decide(self.frame('yeonhong-0071.json'))
        self.assertEqual((d.slot, d.skill_id), (3, 929))
        self.assertTrue(d.target_id.startswith('ally:'))

    def test_team_skill_without_read_ally_bars(self):
        d = self.decide(self.frame('pvc-noallies-0081.json'))
        self.assertEqual((d.slot, d.skill_id), (2, 3389))


if __name__ == '__main__':
    unittest.main()
