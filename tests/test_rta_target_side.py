import copy,json,time,unittest
from pathlib import Path
from unittest.mock import Mock
import cv2
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
cv2.setNumThreads(1)

from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.world_arena_screen import ArrowTargets
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena import Controller
from swmanager.world_arena_live import WorldVision
from swmanager.vision import Recognizer


class TargetSideRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile=json.loads((ROOT/'profiles/rta-local-account1.json').read_text('utf8'))
        cls.planner=SkillPlanner.load(ROOT/cls.profile['catalog'])
        cls.rec=Recognizer(ROOT/'profiles/account1.json')
        cls.directory=ROOT/'evidence/rta-target-side-20261105'

    def adapter(self):
        controller=Controller('account1',self.profile['favorites'],planner=self.planner)
        controller.budget.reserve('target-side-replay',30)
        adapter=WorldScreenAdapter('account1',controller,WorldVision(ROOT/'profiles',self.rec.energy_bank),
                                   copy.deepcopy(self.profile),ROOT)
        adapter.combat=True
        adapter.turn_actor='16115'
        adapter.turn_number=32
        adapter.own_turn=True
        adapter.last_turn_timer=1
        controller.data['selection']={'token':'target-side-replay:turn:32','slot':2,'skill_id':1147}
        return adapter,controller

    def test_actual_bouncing_ally_keeps_all_four_target_ids(self):
        adapter,_=self.adapter()
        for name in ('stall-1793843519685379000.png','0075.jpg'):
            frame=adapter.describe(Image.open(self.directory/name),time.monotonic())
            self.assertEqual((frame['verified'],frame['stage'],frame['selected_skill']),(True,'turn',2))
            self.assertEqual(set(frame['controls']['target']),{'ally:0','ally:1','ally:2','ally:3'})
            self.assertFalse(frame['enemies'])
            self.assertLess(abs(frame['controls']['target']['ally:3'][0]-1463),6)
            self.assertLess(frame['allies'][3]['hp'],.6)

    def test_catalog_drives_enemy_ally_allies_and_self_without_overrides(self):
        adapter,_=self.adapter()
        expected={'enemy':'enemy','ally':'ally','allies':'ally','self':'ally','unknown':None,'passive':None}
        found=set()
        for identity,monster in self.planner.catalog['monsters'].items():
            for sid in monster['skill_ids']:
                skill=self.planner.catalog['skills'][str(sid)]
                target=skill['target']
                if target in found or target not in expected:
                    continue
                panel={'verified':True,'actor_com2us_id':identity,'selected_skill':skill['slot']}
                self.assertEqual(adapter.selected_target_side(panel),expected[target],(identity,sid,target))
                found.add(target)
        self.assertEqual(found,set(expected))
        for panel in ({},{'verified':False,'actor_com2us_id':'16115','selected_skill':2},
                      {'verified':True,'actor_com2us_id':'missing','selected_skill':2},
                      {'verified':True,'actor_com2us_id':'16115','selected_skill':None}):
            self.assertIsNone(adapter.selected_target_side(panel))

    def test_unknown_slot_geometry_and_enemy_targets_preserved(self):
        reference=Image.open(ROOT/self.profile['arrow_reference'])
        reader=ArrowTargets(reference,self.profile['arrow_boxes'])
        before=reader.describe(Image.open(self.directory/'0075.jpg'))
        self.assertTrue(any(unit['side']=='enemy' for unit in before))
        self.assertEqual(before,reader.describe(Image.open(self.directory/'0075.jpg'),target_side=None))
        expected=reader.describe(reference)
        self.assertTrue(expected)
        enemy=reader.describe(reference,target_side='enemy')
        # A named enemy side may add verified HP-bar targets whose arrow is hidden (2026-11-10).
        self.assertTrue(all(any(u['arrow']==e['arrow'] and u['hp']==e['hp'] for u in enemy) for e in expected))
        self.assertEqual(reader.describe(Image.new('RGB',(1000,562)),target_side='ally'),[])

    def test_enemy_cache_never_crosses_into_selected_heal(self):
        adapter,_=self.adapter()
        image=Image.open(self.directory/'0075.jpg')
        adapter.targets.describe=Mock(return_value=[])
        adapter.targets.visible_enemy_health=Mock(return_value=[{
            'id':'enemy:hp:0','side':'enemy','point':[125,303],'hp':1}])
        unit={'id':'enemy:0','side':'enemy','point':[125,303],'arrow':[125,178],'hp':1}
        for slot,side in ((1,'enemy'),(2,'enemy'),(None,None)):
            adapter.arrow_target_cache=(('target-side-replay',32,'16115',slot,side),time.monotonic(),[unit])
            frame=adapter.describe(image,time.monotonic())
            self.assertFalse(frame['controls']['target'])
        adapter.targets.visible_enemy_health.assert_not_called()


if __name__=='__main__':
    unittest.main(verbosity=2)
