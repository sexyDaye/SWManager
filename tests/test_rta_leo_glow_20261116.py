import json,unittest
from pathlib import Path
from PIL import Image
from swmanager.world_arena_screen import SkillPanel
from swmanager.world_arena import catalog_decision
from swmanager.skill_catalog import SkillPlanner
ROOT=Path(__file__).resolve().parents[1]
class LeoGlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=json.loads((ROOT/'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))
        cls.case=json.loads((ROOT/'qa-native/world-audit-20261116/leo-case.json').read_text(encoding='utf8'))
    def test_actual_low_hp_torrent_is_ready_across_all_accounts(self):
        im=Image.open(ROOT/'qa-native/world-audit-20261116/leo-missed-full.png').convert('RGB')
        for account in ('account1','account2','account3'):
            profile=json.loads((ROOT/f'profiles/world-arena-{account}.json').read_text(encoding='utf8'))
            ids=list(dict.fromkeys(list(profile['favorites'])+['16613']))
            panel=SkillPanel(self.catalog,ROOT/'data-reference/swarfarm/icons/skills',ids)
            for size in ((1920,1080),(1280,720),(1000,562)):
                with self.subTest(account=account,size=size):
                    f=panel.describe(im.resize(size,Image.Resampling.LANCZOS))
                    self.assertTrue(f['verified']);self.assertEqual(str(f['actor_com2us_id']),'16613')
                    self.assertTrue(f['ready_skills'].get(1090));self.assertFalse(f['ready_skills'].get(1096))
    def test_actual_frame_selects_skill_two_after_repaired_panel(self):
        frame=self.case['saved']['frame'];p=SkillPlanner(self.catalog)
        self.assertEqual(catalog_decision(p,frame).slot,1)
        fixed=dict(frame,ready_skills={**frame['ready_skills'],'1090':True})
        # Initial skill choice uses live enemy units. The selected skill's
        # own target mask is read again before any target input is permitted.
        fixed['valid_skill_targets']=None;fixed['force_basic_attack']=False
        self.assertEqual(catalog_decision(p,fixed).slot,2)
    def test_today_cooldown_panels_stay_unavailable(self):
        rows=json.loads((ROOT/'qa-native/world-audit-20261116/panel-replay-before.json').read_text(encoding='utf8'))['rows']
        panel=SkillPanel(self.catalog,ROOT/'data-reference/swarfarm/icons/skills',['16613','16615'])
        checked=0
        for row in rows:
            actor=row['actor'];sid=1090 if actor=='16613' else 1091 if actor=='16615' else None
            if sid is None or row['old_ready'].get(str(sid)) is not False:continue
            path=ROOT/'data-runtime/world-arena-evidence'/row['match']/Path(row['file']).with_suffix('.jpg')
            with Image.open(path) as im:f=panel.describe(im)
            self.assertIsNot(f.get('ready_skills',{}).get(sid),True,(row['match'],row['file']))
            checked+=1
        self.assertGreaterEqual(checked,30)
