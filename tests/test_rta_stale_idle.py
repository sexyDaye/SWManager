import importlib.util,json,pathlib,sys,unittest
from unittest.mock import Mock
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import swmanager.world_arena_runtime as m
from swmanager.world_arena import Controller,Action

class StaleIdleTests(unittest.TestCase):
 def runner(self):
  c=Controller('account2',list('abcdefghij'));c.budget.reserve('match',30)
  sent=[];alerts=[];r=m.LocalRunner(c,lambda a,f:sent.append(a) is None,alerts.append)
  r.stage=('match','animation','animation');r.last_progress=0.;r.last_frame=1.;r.last_owned_turn=False
  return c,r,sent,alerts
 def frame(self,stage='animation',**kw):
  return {'account':'account2','match_id':'match','stage':stage,'stage_id':stage,
          'verified':True,'own_turn':False,'captured_at':2.,'controls':{},**kw}
 def test_stale_passive_wait_never_dispatches_or_stops_batch(self):
  for stage in ['animation','opponent_pick','matching']:
   with self.subTest(stage=stage):
    c,r,sent,alerts=self.runner();before=dict(c.budget.data)
    self.assertIsNone(r.step(self.frame(stage),3.))
    self.assertEqual(sent,[]);self.assertEqual(alerts,[]);self.assertFalse(r.queue_blocked)
    self.assertEqual(c.budget.data,before);self.assertEqual(r.last_frame,1.);self.assertEqual(r.last_progress,0.)
 def test_stale_actionable_frame_still_blocks_without_dispatch(self):
  for stage in ['turn','pick','ban','leader']:
   with self.subTest(stage=stage):
    c,r,sent,alerts=self.runner()
    r.step(self.frame(stage,own_turn=True),3.)
    self.assertEqual(sent,[]);self.assertEqual(alerts[0]['reason'],'stale_frame');self.assertTrue(r.queue_blocked)
 def test_unknown_or_unowned_flag_missing_is_not_positive_idle(self):
  for stage,own in [('unknown',False),('turn_pending',False),('animation',None),('animation',True)]:
   with self.subTest(stage=stage,own=own):
    c,r,sent,alerts=self.runner();r.step(self.frame(stage,own_turn=own),3.)
    self.assertEqual(sent,[]);self.assertEqual(alerts[0]['reason'],'stale_frame')
 def test_stale_missing_timer_never_releases_last_verified_own_turn(self):
  c,r,sent,alerts=self.runner();r.last_owned_turn=True;r.stage=('match','turn','turn:7')
  r.step(self.frame(captured_at=.1),.5)
  self.assertTrue(r.last_owned_turn);self.assertFalse(alerts)
  r.step(self.frame(captured_at=2.),3.)
  self.assertEqual(sent,[]);self.assertTrue(r.last_owned_turn);self.assertEqual(alerts[0]['reason'],'stale_frame')
 def test_stale_passive_frame_never_acknowledges_pending_input(self):
  for kind in ['target','skill','confirm_leader','queue']:
   with self.subTest(kind=kind):
    c,r,sent,alerts=self.runner();a=Action(kind,'enemy:0','match:'+kind)
    r.pending=(a,0.,r.stage);saved={'kind':kind,'value':a.value,'token':a.token};c.data['pending_action']=saved
    r.step(self.frame(),3.)
    self.assertEqual(r.pending[0],a);self.assertIs(c.data['pending_action'],saved)
    self.assertEqual(sent,[]);self.assertEqual(alerts[0]['reason'],'stale_frame')
 def test_saved_pending_after_restart_is_not_released_by_idle(self):
  c,r,sent,alerts=self.runner();saved={'kind':'target','value':'enemy:0','token':'old'};c.data['pending_action']=saved
  r.step(self.frame(),3.)
  self.assertIs(c.data['pending_action'],saved);self.assertEqual(sent,[]);self.assertEqual(alerts[0]['reason'],'stale_frame')
 def test_unverified_owned_turn_keeps_existing_deadline(self):
  c,r,sent,alerts=self.runner();r.last_owned_turn=True;r.stage=('match','turn','turn:7');r.last_frame=1.
  f=self.frame('turn_pending',verified=False,own_turn=True,stage_id='turn:7',captured_at=7.1)
  r.step(f,7.1)
  self.assertEqual(sent,[]);self.assertEqual(alerts[0]['reason'],'screen_facts_unverified')
 def test_next_fresh_turn_can_dispatch_after_idle_drop(self):
  c,r,sent,alerts=self.runner();r.step(self.frame(),3.)
  c.plan=Mock(return_value=Action('skill',2,'match:turn:1:skill'))
  f=self.frame('turn',stage_id='turn:1',own_turn=True,captured_at=3.1)
  a=r.step(f,3.1)
  self.assertEqual(a.kind,'skill');self.assertEqual(len(sent),1);self.assertFalse(alerts);self.assertFalse(r.queue_blocked)
 def test_actual_three_loading_screens_are_passive_and_do_not_stop(self):
  from PIL import Image
  from swmanager.vision import Recognizer
  from swmanager.skill_catalog import SkillPlanner
  from swmanager.world_arena_live import WorldVision
  from swmanager.world_arena_adapter import WorldScreenAdapter
  p=json.loads((ROOT/'profiles/rta-local-account2.json').read_text(encoding='utf8'))
  planner=SkillPlanner.load(ROOT/p['catalog']);rec=Recognizer(ROOT/'profiles/account2.json')
  fixtures=[('366dd199b0154ff3842eb5929d3852f1',203),('cdfa095621c6479a9dc2326ee20189f1',313),('0873cb39f1594640a4d22a9fbb37aa0f',389)]
  for match,turn in fixtures:
   with self.subTest(match=match):
    c=Controller('account2',p['favorites'],planner=planner);c.budget.reserve(match,30)
    a=WorldScreenAdapter('account2',c,WorldVision(ROOT/'profiles',rec.energy_bank),p,ROOT)
    a.combat=True;a.turn_number=turn;a.own_turn=False;a.last_stage='animation'
    image=Image.open(ROOT/'evidence/rta-stale-idle-20261106'/(match+'.jpg'))
    f=a.describe(image,2.)
    self.assertEqual((f['stage'],f['verified'],f['own_turn']),('animation',True,False));self.assertEqual(f['controls'],{})
    sent=[];alerts=[];r=m.LocalRunner(c,lambda *x:sent.append(x) is None,alerts.append)
    r.stage=(match,'animation','animation');r.last_progress=0.;r.last_owned_turn=False
    r.step(f,3.)
    self.assertEqual(sent,[]);self.assertFalse(alerts);self.assertFalse(r.queue_blocked)

if __name__=='__main__':unittest.main(verbosity=2)
