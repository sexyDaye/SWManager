import unittest
from pathlib import Path
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer
from swmanager.reports import account_summary,readable_summary
import test_safety as fixture
ROOT=Path(__file__).resolve().parents[1]
class LiveBattleTitle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.r=Recognizer(ROOT/'profiles/account1.json')
    def test_both_real_dragon_frames_override_saved_raid_in_mobile(self):
        for name in ('account1','account2'):
            raw=Image.open(ROOT/f'qa-native/report-title-20261025/{name}.png').convert('RGB')
            for width in (1000,1210,1250,1920):
                o=self.r.recognize(raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS))
                self.assertEqual(o.facts.get('dungeon'),'dragon')
                s={'id':name,'state':o.state,'dungeon':'raid','last_seen':100,'observed_activity':{'state':o.state,'facts':o.facts},'progress':{'count':15,'total':30,'updated':100}}
                self.assertEqual(readable_summary(s,100)['title'],'용던 · 심연 하드')
    def test_missing_title_never_claims_saved_raid_is_actual_battle(self):
        s={'state':'running','dungeon':'raid','last_seen':100,'progress':{'count':7,'total':30,'updated':100}}
        self.assertEqual(account_summary(s,100)['title'],'던전 · 종류 확인 중')
    def test_title_needs_dungeon_name_and_difficulty(self):
        raw=Image.open(ROOT/'qa-native/report-title-20261025/account1.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        title=next(t for t in self.r.navigation.battle_titles if t.get('dungeon')=='dragon')
        for a in title['anchors']:
            im=raw.copy();ImageDraw.Draw(im).rectangle(a['roi'],fill='black')
            self.assertNotEqual(self.r.navigation.battle_context(im).get('dungeon'),'dragon')
    def test_confirmed_actual_dungeon_replaces_stale_saved_raid(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w
        w.store.flag(w.id,'dungeon','raid')
        facts={'energy':'500','battle_name':'용던 · 심연 하드','battle_supported':True,'dungeon':'dragon','difficulty':'hard'}
        f.screen('running',facts,0);f.screen('running',facts,.1)
        self.assertEqual(w.store.flag(w.id,'dungeon'),'dragon')
    def test_pending_user_change_is_not_overwritten_by_current_battle(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w
        w.store.flag(w.id,'dungeon','raid');w.store.flag(w.id,'dungeon_change_pending','raid')
        facts={'energy':'500','battle_supported':True,'dungeon':'dragon','difficulty':'hard'}
        f.screen('running',facts,0);f.screen('running',facts,.1)
        self.assertEqual(w.store.flag(w.id,'dungeon'),'raid')
