import unittest
from pathlib import Path
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer,Observation
from unittest.mock import Mock
import test_safety as fixture
ROOT=Path(__file__).resolve().parents[1]
class ArenaPauseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.r=Recognizer(ROOT/'profiles/account2.json')
    def test_paused_and_already_active_controls_are_distinct(self):
        for name,state in [('paused','arena_battle_paused'),('active','arena_battle')]:
            raw=Image.open(ROOT/f'qa-native/arena-pause-20261024/{name}.png').convert('RGB')
            for width in (1000,1210,1920):
                o=self.r.recognize(raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS))
                self.assertEqual(o.state,state)
                self.assertNotEqual(o.facts.get('arena_action'),'arena_auto')
    def test_pause_requires_all_three_independent_labels(self):
        raw=Image.open(ROOT/'qa-native/arena-pause-20261024/paused.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        for a in self.r.arena.rules['arena_battle_paused']['anchors']:
            im=raw.copy();ImageDraw.Draw(im).rectangle(a['roi'],fill='black')
            self.assertNotEqual(self.r.arena.facts(im).get('state'),'arena_battle_paused')
    def test_verified_pause_resumes_without_starting_another_battle(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.cfg['arena_rivals_enabled']=True;w.streak=2;a=w.arena_cycle;a.phase='drain';a.tap=Mock(return_value=True)
        self.assertTrue(a.tick(Observation('arena_battle_paused',{'arena_action':'arena_resume','arena_xy':[500,245]},{}),20))
        self.assertEqual(a.tap.call_args.args[1:3],('arena_resume',[500,245]))
        self.assertEqual(f.store.unresolved(w.id),[])
