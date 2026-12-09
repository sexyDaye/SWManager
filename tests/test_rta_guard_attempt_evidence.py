import unittest,json,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch,PropertyMock
from PIL import Image
from swmanager.world_arena import Action
from swmanager.world_arena_runtime import GuardedDispatcher
from swmanager.world_arena_live import WorldCycle,save_evidence,day
from swmanager.windows_input import WindowsInputError


class GuardAttemptEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.now=1.;self.fresh=self.frame(1.);self.tap=Mock(return_value=True)
        self.capture=Mock(side_effect=lambda:self.fresh)
        self.d=GuardedDispatcher(self.capture,self.tap,lambda:self.now,lambda:False)
        self.action=Action('target','enemy:0','target')

    def frame(self,t,**kw):
        return {**dict(account='account1',match_id='match',stage='turn',stage_id='turn1',
            actor_id='a',selected_skill=1,own_turn=True,verified=True,captured_at=t,size=(1000,562),
            controls={'target':{'enemy:0':[100,100]}}),**kw}

    def cycle(self):
        c=object.__new__(WorldCycle)
        c.w=SimpleNamespace(id='account1',cfg={'data_dir':'offline-evidence'})
        c.evidence_number=128;c.evidence_futures=[];c.last_evidence_stage=('match','turn','turn1')
        c.adapter=SimpleNamespace(metrics={},last_frames=[])
        c.runtime=SimpleNamespace(dispatch=self.d,pending=None,metrics={},controller=SimpleNamespace(data={}))
        return c

    def test_failed_fresh_guard_replaces_previous_success_and_keeps_fresh_facts(self):
        self.assertTrue(self.d(self.action,self.frame(1.)))
        self.now=1.2;self.fresh=self.frame(1.2,controls={})
        self.assertFalse(self.d(self.action,self.frame(1.2)))
        self.assertIsNone(self.d.last_dispatched_facts)
        self.assertEqual(self.d.last_attempt['fresh'],self.fresh)
        self.assertEqual(self.d.last_attempt['sequence'],2)
        self.assertEqual(self.d.last_attempt['outcome'],'rejected')
        self.assertIs(self.d.last_attempt['sent'],False)
        self.tap.assert_called_once_with((100,100))

    def test_capture_rejection_does_not_reuse_old_success_facts(self):
        self.d(self.action,self.frame(1.))
        self.capture.side_effect=WindowsInputError('windows_focus_changed')
        self.assertFalse(self.d(self.action,self.frame(1.)))
        self.assertIsNone(self.d.last_attempt['fresh'])
        self.assertEqual(self.d.last_attempt['reason'],'windows_focus_changed')
        self.assertEqual(self.d.last_attempt['outcome'],'rejected')

    def test_uncertain_input_is_never_described_as_a_known_non_dispatch(self):
        self.tap.side_effect=WindowsInputError('windows_click_uncertain')
        with self.assertRaises(WindowsInputError):self.d(self.action,self.frame(1.))
        self.assertIsNone(self.d.last_attempt['sent'])
        self.assertEqual(self.d.last_attempt['outcome'],'uncertain')
        self.assertEqual(self.d.last_attempt['fresh'],self.fresh)

    def test_failed_same_stage_no_action_attempt_is_saved_once_with_distinct_timestamp(self):
        self.now=1.2;self.fresh=self.frame(1.2,controls={})
        self.d(self.action,self.frame(1.1))
        c=self.cycle();image=Mock();calls=[]
        pool=Mock();pool.submit.side_effect=lambda *args:calls.append(args) or SimpleNamespace(done=lambda:True)
        with patch('swmanager.world_arena_live.FRAME_POOL',pool):
            c.record_frame_evidence(image,self.frame(1.1),None)
            c.record_frame_evidence(image,self.frame(1.1),None)
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][1].name,'tail-000')
        metadata=calls[0][3]
        self.assertEqual(metadata['frame']['captured_at'],1.1)
        self.assertEqual(metadata['guard_attempt']['fresh']['captured_at'],1.2)
        self.assertEqual(metadata['guard_attempt']['action']['value'],'enemy:0')
        self.assertIsNone(metadata['dispatch_frame'])

    def test_focus_state_is_snapshotted_before_later_controller_changes(self):
        self.d(self.action,self.frame(1.))
        c=self.cycle();c.runtime.controller.data['focus_fire']={'account':'account1','match_id':'match','target_uid':'uid:A'}
        calls=[];pool=Mock()
        pool.submit.side_effect=lambda *args:calls.append(args) or SimpleNamespace(done=lambda:True)
        with patch('swmanager.world_arena_live.FRAME_POOL',pool):c.record_frame_evidence(Mock(),self.frame(1.),self.action)
        c.runtime.controller.data['focus_fire']['target_uid']='uid:B'
        self.assertEqual(calls[0][3]['focus_fire']['target_uid'],'uid:A')

    def test_tick_queues_serializable_error_evidence_before_reraising(self):
        for error in (WindowsInputError('windows_click_uncertain'),OSError('capture failed')):
            with self.subTest(error=type(error).__name__):
                self.setUp();c=self.cycle();c.task={'day':day()};c.runtime.queue_blocked=False
                c.runtime.controller.budget=SimpleNamespace(data={'pending':None})
                c.w.cfg['mode']='live';c.w.operation=None;c.w.store=SimpleNamespace(unresolved=lambda account:[])
                c.stopped=Mock(return_value=False);c.reload_validation_adapter=Mock()
                c.facts=Mock(return_value=self.frame(1.));c.record_wings=Mock()
                c.reconcile_idle_result=Mock(return_value=False);c.hold_stopped_queue=Mock(return_value=False)
                c.open_lobby_dungeon=Mock(return_value=False)
                if isinstance(error,WindowsInputError):self.tap.side_effect=error
                else:self.capture.side_effect=error
                c.runtime.step=lambda f,now:self.d(self.action,f)
                calls=[];pool=Mock()
                pool.submit.side_effect=lambda *args:calls.append(args) or SimpleNamespace(done=lambda:True)
                image=Image.new('RGB',(2,2))
                with patch.object(WorldCycle,'active',new_callable=PropertyMock,return_value=True),patch('swmanager.world_arena_live.FRAME_POOL',pool):
                    with self.assertRaises(type(error)) as caught:c.tick(image,1.)
                self.assertIs(caught.exception,error)
                self.assertEqual(len(calls),1)
                metadata=json.loads(json.dumps(calls[0][3]))
                expected='uncertain' if isinstance(error,WindowsInputError) else 'error'
                self.assertEqual(metadata['guard_attempt']['outcome'],expected)
                self.assertIsNone(metadata['guard_attempt']['sent'])
                with tempfile.TemporaryDirectory() as directory:
                    path=Path(directory)/'attempt'
                    save_evidence(path,image,calls[0][3])
                    saved=json.loads(path.with_suffix('.json').read_text(encoding='utf8'))
                    self.assertEqual(saved['guard_attempt']['outcome'],expected)


if __name__=='__main__':unittest.main()
