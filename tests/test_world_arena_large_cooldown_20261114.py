"""Saved cooldown-1 glyph variants must veto brightness-based readiness."""
import json
from pathlib import Path
import unittest

from PIL import Image
from swmanager.world_arena_screen import SkillPanel

ROOT=Path(__file__).resolve().parents[1]
EVIDENCE=ROOT/'data-runtime/world-arena-evidence'
WORK=ROOT/'qa-native/world-audit-20261114'
WOOSA='f03ea995965e4b35b6b54e81430021b6'


class LargeCooldown(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=json.loads((ROOT/'data-reference/swarfarm/catalog.json').read_text(encoding='utf-8'))
        cls.icons=ROOT/'data-reference/swarfarm/icons/skills'
        if not (EVIDENCE/WOOSA/'0097.jpg').exists():
            raise unittest.SkipTest('saved live cooldown evidence required')

    def panel(self,actor):
        return SkillPanel(self.catalog,self.icons,[actor])

    def describe(self,panel,mid,name):
        with Image.open(EVIDENCE/mid/name) as image:return panel.describe(image)

    def test_large_one_on_woosa_shield_is_unavailable(self):
        f=self.describe(self.panel('18611'),WOOSA,'0097.jpg')
        self.assertTrue(f['verified'])
        self.assertEqual(f['actor_com2us_id'],'18611')
        self.assertFalse(f['ready_skills'][1197])
        self.assertTrue(f['evidence']['1197']['cooldown_visible'])
        self.assertTrue(f['ready_skills'][1187])
        self.assertFalse(f['ready_skills'][1194])

    def test_all_saved_large_one_candidates_are_unavailable(self):
        path=WORK/'cooldown-large-mask-hits.json'
        if not path.exists():self.skipTest('candidate audit required')
        rows=json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(len(rows),17)
        panel=self.panel('18611')
        for row in rows:
            with self.subTest(match=row['match'],file=row['file']):
                name=Path(row['file']).with_suffix('.jpg').name
                f=self.describe(panel,row['match'],name)
                self.assertTrue(f['verified'])
                self.assertFalse(f['ready_skills'][1197])
                self.assertTrue(f['evidence']['1197']['cooldown_visible'])

    def test_real_ready_icons_remain_ready_for_each_account(self):
        cases=(('account1','3ada62ee16444e54826fb79ae0b9baf6','0030.jpg','15712',1156,1163,1166),
               ('account2','84a0b3daa26d45728b6308955a12c823','0034.jpg','20714',1391,1393,1400),
               ('account3','bfc322b101114c06be5084b139a5acf9','0031.jpg','16613',1086,1090,1096))
        for account,mid,name,actor,basic,active,passive in cases:
            with self.subTest(account=account):
                f=self.describe(self.panel(actor),mid,name)
                self.assertTrue(f['verified'])
                self.assertTrue(f['ready_skills'][basic])
                self.assertTrue(f['ready_skills'][active])
                self.assertFalse(f['ready_skills'][passive])
                self.assertNotIn('cooldown_visible',f['evidence'][str(active)])

    def test_bright_white_ready_icons_are_not_mistaken_for_cooldown_one(self):
        f=self.describe(self.panel('18611'),WOOSA,'0036.jpg')
        self.assertTrue(f['verified'])
        for sid in (1187,1194,1197):
            self.assertTrue(f['ready_skills'][sid],sid)
            self.assertNotIn('cooldown_visible',f['evidence'][str(sid)])

    def test_exact_icon_cache_does_not_preserve_old_cooldown_annotation(self):
        panel=self.panel('18611')
        for name,ready in (('0036.jpg',True),('0097.jpg',False),('0036.jpg',True),('0097.jpg',False)):
            f=self.describe(panel,WOOSA,name)
            self.assertEqual(f['ready_skills'][1197],ready)
            self.assertEqual(f['evidence']['1197'].get('cooldown_visible',False),not ready)

    def test_existing_small_one_and_emulator_hotkeys_stay_distinct(self):
        with Image.open(ROOT/'qa-native/world-arena-20261031/account1-cooldown-one.jpg') as image:
            f=self.panel('16115').describe(image)
        self.assertTrue(f['ready_skills'][1145])
        self.assertFalse(f['ready_skills'][1147])
        self.assertFalse(f['ready_skills'][1155])


if __name__=='__main__':unittest.main()
