"""Large cooldown overlays identify Woosa without authorizing upper skills."""
import json
import unittest
from pathlib import Path
from PIL import Image
from swmanager.world_arena_screen import SkillPanel
from swmanager.world_arena import catalog_decision
from swmanager.skill_catalog import SkillPlanner

ROOT=Path(__file__).resolve().parents[1]
WORK=ROOT/'qa-native/world-audit-20261116'

class WoosaCooldown(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=json.loads((ROOT/'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))
        cls.stalls=json.loads((WORK/'stall-panels-before.json').read_text(encoding='utf8'))
        cls.audit=json.loads((WORK/'audit.json').read_text(encoding='utf8'))

    def panel(self,account):
        profile=json.loads((ROOT/f'profiles/world-arena-{account}.json').read_text(encoding='utf8'))
        return SkillPanel(self.catalog,ROOT/'data-reference/swarfarm/icons/skills',
                          list(dict.fromkeys(profile['favorites']+['18611','23115'])))

    def test_all_five_stalled_cd_two_panels_allow_basic_for_every_account(self):
        cases=[r for r in self.stalls if r['account']=='account3' and r['panel'].get('icons')]
        self.assertEqual(len(cases),5)
        planner=SkillPlanner(self.catalog)
        for account in ('account1','account2','account3'):
            panel=self.panel(account)
            for case in cases:
                source=ROOT/'data-runtime/world-arena-evidence'/case['match']/Path(case['file']).with_suffix('.png')
                with Image.open(source) as image:
                    for size in ((1920,1080),(1280,720),(1000,562)):
                        with self.subTest(account=account,match=case['match'],size=size):
                            f=panel.describe(image.resize(size,Image.Resampling.LANCZOS))
                            self.assertTrue(f['verified']);self.assertEqual(f['actor_com2us_id'],'18611')
                            self.assertTrue(f['ready_skills'][1187])
                            self.assertFalse(f['ready_skills'][1194]);self.assertFalse(f['ready_skills'][1197])
                            frame={**f,'monster_identity_verified':True,'combat_state_verified':True,
                                   'actor_state':{'id':'18611','hp':.8},'allies':[],
                                   'enemies':[{'id':'enemy:0','hp':.8}]}
                            self.assertEqual(catalog_decision(planner,frame).slot,1)

    def test_recorded_available_upper_skills_remain_available(self):
        panel=self.panel('account3');seen=set();checked=set()
        for match in self.audit['matches']:
            for attempt in match['guard_attempts']:
                fresh=attempt.get('fresh') or {}
                if str(fresh.get('actor_com2us_id'))!='18611':continue
                ready=fresh.get('ready_skills') or {}
                upper={sid for sid in (1194,1197) if ready.get(str(sid)) is True}
                key=(match['id'],attempt['file'])
                if not upper or key in seen:continue
                seen.add(key)
                source=ROOT/'data-runtime/world-arena-evidence'/match['id']/Path(attempt['file']).with_suffix('.jpg')
                with Image.open(source) as image:actual=panel.describe(image)
                self.assertTrue(actual['verified'],key)
                for sid in upper:
                    self.assertTrue(actual['ready_skills'].get(sid),(key,sid))
                    checked.add(sid)
        self.assertEqual(checked,{1194,1197})

    def test_locked_reference_is_identification_only(self):
        # Both captured upper icons are dim despite template gain ~= 1. Their
        # reference identity must remain an unconditional readiness veto.
        panel=self.panel('account3')
        sample=ROOT/'profiles/templates/world_arena/skill-locked-1194-woosa-cd2-20261116.png'
        import numpy as np
        match=panel.icon(np.asarray(Image.open(sample).convert('RGB')))
        self.assertTrue(match['matches'][0]['readiness_blocked'])
        self.assertEqual(match['matches'][0]['skill_id'],1194)

    def test_recorded_dark_demon_cd_two_allows_basic_and_never_passive(self):
        path=ROOT/'data-runtime/world-arena-evidence/1109de0782654c06a90f0915b1eda643/stall-1794807556574063100.png'
        for account in ('account1','account2','account3'):
            panel=self.panel(account)
            with Image.open(path) as image:
                for size in ((1920,1080),(1280,720),(1000,562)):
                    with self.subTest(account=account,size=size):
                        f=panel.describe(image.resize(size,Image.Resampling.LANCZOS))
                        self.assertTrue(f['verified']);self.assertEqual(f['actor_com2us_id'],'23115')
                        self.assertTrue(f['ready_skills'][2290])
                        self.assertFalse(f['ready_skills'][2295]);self.assertFalse(f['ready_skills'][2300])

    def test_recorded_dark_demon_ready_skill_two_stays_ready(self):
        panel=self.panel('account2');checked=0
        for match in self.audit['matches']:
            for attempt in match['guard_attempts']:
                fresh=attempt.get('fresh') or {}
                if str(fresh.get('actor_com2us_id'))!='23115':continue
                if (fresh.get('ready_skills') or {}).get('2295') is not True:continue
                source=ROOT/'data-runtime/world-arena-evidence'/match['id']/Path(attempt['file']).with_suffix('.jpg')
                with Image.open(source) as image:f=panel.describe(image)
                self.assertTrue(f['verified']);self.assertTrue(f['ready_skills'][2295])
                self.assertFalse(f['ready_skills'][2300]);checked+=1
        self.assertGreater(checked,0)
