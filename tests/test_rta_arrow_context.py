import copy,importlib.util,json,os,pathlib,sys,time,unittest
import numpy as np
from PIL import Image
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));HERE=ROOT/'evidence/rta-arrow-context-20261106'
import swmanager.world_arena_screen as m
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena import Controller
from swmanager.world_arena_live import WorldVision
from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.vision import Recognizer

class ArrowContextTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.p=json.loads((ROOT/'profiles/rta-local-account2.json').read_text(encoding='utf8'));cls.planner=SkillPlanner.load(ROOT/cls.p['catalog']);cls.rec=Recognizer(ROOT/'profiles/account2.json')
 def adapter(self):
  c=Controller('account2',self.p['favorites'],planner=self.planner)
  return WorldScreenAdapter('account2',c,WorldVision(ROOT/'profiles',self.rec.energy_bank),self.p,ROOT)
 def image(self,match,number):return Image.open(HERE/(match+'-'+number+'.jpg'))
 def test_actual_own_skill_area_glow_never_becomes_enemy(self):
  a=self.adapter()
  for match,number,bad in [('114432fc16874a66b0ffc44a5128f0db','0110',(802,513)),('366dd199b0154ff3842eb5929d3852f1','0062',(730,524)),('ff974887cc02426086c47462ac7cfb94','0092',(157,224))]:
   with self.subTest(match=match):
    im=self.image(match,number);targets=a.targets.describe(im,'enemy')
    self.assertFalse(any(abs(u['point'][0]-bad[0])<15 and abs(u['point'][1]-bad[1])<15 for u in targets))
    self.assertTrue(all(u['point'][1]<400 for u in targets))
    # Empty exact arrows expose only the existing fresh enemy-HP fallback.
    if not targets:self.assertTrue(a.targets.visible_enemy_health(im))
 def test_actual_selected_s2_keeps_all_three_verified_enemies(self):
  a=self.adapter();im=self.image('5434537f9b9d46c4b9f84834e70bd5b3','0077');panel=a.panel.describe(im)
  self.assertEqual(panel['selected_skill'],2);self.assertEqual(a.selected_target_side(panel),'enemy')
  units=a.targets.describe(im,'enemy')
  # 2026-11-10: the frame shows four arrows; the fourth enemy (65% HP, the lowest) was missed before.
  self.assertEqual([u['point'] for u in units],[[303,192],[474,197],[627,197],[788,181]])
  self.assertAlmostEqual(units[3]['hp'],.65,delta=.02)
 def test_tall_timer_covered_enemy_remains_arrow_target(self):
  a=self.adapter();im=Image.open(HERE/'account1-arrow-behind-timer.jpg')
  units=a.targets.describe(im,'enemy');self.assertTrue(units)
  # 2026-11-20: the right enemy's yellow arrow also peeks above the timer and
  # no Provoke icon is on our side, so both enemies are legal targets.
  self.assertEqual([u['point'] for u in units],[[325,173],[631,161]])
 def low_fill_image(self,width=1):
  a=self.adapter();im=m.normalized(self.image('5434537f9b9d46c4b9f84834e70bd5b3','0077')).copy()
  im[98:108,275:360]=(45,45,45)
  if width:im[98:108,275:275+width]=(30,200,30)
  return a,im
 def test_positive_one_pixel_fill_with_arrow_level_and_atb_remains_legal(self):
  for width in (1,2,4,7):
   with self.subTest(width=width):
    a,im=self.low_fill_image(width);units=a.targets.describe(im,'enemy')
    self.assertTrue(any(abs(u['point'][0]-303)<10 for u in units))
    self.assertIn((275,98,width,10),a.targets.enemy_health_bars(im,1))
 def test_zero_fill_is_not_an_alive_target(self):
  a,im=self.low_fill_image(0);units=a.targets.describe(im,'enemy')
  self.assertFalse(any(abs(u['point'][0]-303)<10 for u in units))
 def test_green_fill_without_independent_level_or_atb_is_rejected(self):
  for missing in ('level','atb'):
   with self.subTest(missing=missing):
    a,im=self.low_fill_image(1)
    if missing=='level':im[86:120,237:270]=(45,45,45)
    else:im[108:130,275:365]=(45,45,45)
    units=a.targets.describe(im,'enemy')
    self.assertFalse(any(abs(u['point'][0]-303)<10 for u in units))
 def test_actual_ally_heal_178_183_boundary_keeps_four_recipients(self):
  p=json.loads((ROOT/'profiles/rta-local-account1.json').read_text(encoding='utf8'));c=Controller('account1',p['favorites'],planner=self.planner);c.budget.reserve('ally-replay',30)
  a=WorldScreenAdapter('account1',c,WorldVision(ROOT/'profiles',self.rec.energy_bank),p,ROOT);a.combat=True;a.turn_actor='16115';a.turn_number=32;a.own_turn=True;a.last_turn_timer=1
  c.data['selection']={'token':'ally-replay:turn:32','slot':2,'skill_id':1147}
  for name in ['stall-1793843519685379000.png','0075.jpg']:
   with self.subTest(name=name):
    f=a.describe(Image.open(HERE/('364aaaf372e9492492628f3e2fc16360-'+name)),time.monotonic())
    self.assertEqual(f['selected_skill'],2);self.assertEqual(set(f['controls']['target']),{'ally:0','ally:1','ally:2','ally:3'});self.assertFalse(f['enemies'])
 def test_actual_critical_low_hp_enemy_remains_selectable(self):
  a=self.adapter()
  for name in ['stall-1793880918269313700','stall-1793880929640211100']:
   with self.subTest(name=name):
    im=self.image('34bd07ddfefd4b448154df9c6f9b835e',name)
    units=a.targets.describe(im,'enemy');fallback=a.targets.visible_enemy_health(im)
    self.assertTrue(units or fallback)
    self.assertTrue(any(590<=u['point'][0]<=660 and u['point'][1]<240 for u in units+fallback))
 def test_actual_leo_s1_enemy_arrows_are_retained(self):
  a=self.adapter();im=self.image('899d8b64992341b3ac8b4159923a66eb','stall-1793881812868745600')
  units=a.targets.describe(im,'enemy')
  # 2026-11-10: all four enemies carry an arrow here (two red, two yellow); only one was read before.
  # 2026-11-20: the two left arrows behind the timer are now matched on their
  # visible part (was: bar position guess); the tap points move a few pixels.
  expected=[[305,172],[470,209],[627,182],[785,242]]
  self.assertEqual(len(units),len(expected))
  for u,e in zip(units,expected):self.assertLessEqual(abs(u['point'][0]-e[0])+abs(u['point'][1]-e[1]),10)
  self.assertTrue(all(u['point'][1]<400 for u in units))
 def test_real_right_enemies_with_empty_atb_tracks_remain_legal(self):
  a=self.adapter()
  for match,number,point in [('f7a0b77eb3554054884714af0a001990','0116',[791,202]),('b9ce120d039d45e0b6215cf61323dd60','0032',[786,203])]:
   with self.subTest(match=match):
    units=a.targets.describe(self.image(match,number),'enemy')
    self.assertIn(point,[u['point'] for u in units])
 def test_actual_compressed_top_hp_border_preserves_three_five_five_statuses(self):
  from rta_local.status_effects import DebuffReader
  im=Image.open(HERE/'account1-debuff-occlusion.jpg')
  units=self.adapter().targets.visible_enemy_health(im)
  self.assertEqual(len(units),3)
  decoded=DebuffReader().read(im,units)
  self.assertEqual([len(u['debuffs']) for u in decoded],[3,5,5])
  self.assertTrue(all(u['debuff_evidence'] for u in decoded))
 def test_unknown_slot_geometry_path_is_unchanged(self):
  a=self.adapter();im=self.image('114432fc16874a66b0ffc44a5128f0db','0110')
  # The legacy unknown-slot fallback keeps its distinct side partition.
  units=a.targets.describe(im)
  self.assertTrue(any(u['side']=='ally' and u['point']==[802,513] for u in units))

if __name__=='__main__':unittest.main(verbosity=2)
