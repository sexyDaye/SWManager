"""2026-11-18 22h: challenge save share-violation retry and entry transition wait (all accounts)."""
import tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from rta_challenge import session as session_module
from rta_challenge.session import Session
from rta_challenge import runtime

class SaveRetry(unittest.TestCase):
    def test_transient_share_violation_is_retried_for_all_accounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            for account in ('account1','account2','account3'):
                s=Session(Path(tmp)/('managed-'+account+'.json'),account,None)
                real=session_module.os.replace;calls=[]
                def flaky(a,b):
                    calls.append(1)
                    if len(calls)<3:raise PermissionError(5,'denied')
                    return real(a,b)
                with patch.object(session_module.os,'replace',side_effect=flaky),patch.object(session_module.time,'sleep'):
                    s.reserve(lives=3)
                self.assertEqual(len(calls),3)
                self.assertEqual(Session(Path(tmp)/('managed-'+account+'.json'),account,None).data['current']['before_lives'],3)

    def test_persistent_denial_still_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Session(Path(tmp)/'x.json','account2',None)
            with patch.object(session_module.os,'replace',side_effect=PermissionError(5,'denied')),patch.object(session_module.time,'sleep'):
                with self.assertRaises(PermissionError):s.save()

class EntryTransition(unittest.TestCase):
    def runner(self,frames,account):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        r=runtime.Runner.__new__(runtime.Runner)
        r.session=Session(Path(tmp.name)/'s.json',account,None);r.entry=object();r.owner=SimpleNamespace(check=lambda:None)
        r.started=time.monotonic();r.last_progress=r.started;r.last_stage=None;r.entry_gate=None;r.navigate_since=None
        r.evidence=Mock();r.planner=SimpleNamespace(choose=lambda f:None);r.context=SimpleNamespace(data={})
        it=iter(frames)
        def capture():
            f=next(it)
            if f is StopIteration:raise KeyboardInterrupt
            return None,time.monotonic(),f
        r.capture=capture
        r.send=Mock(return_value=True)
        return r

    def test_village_transition_after_entry_tap_waits_instead_of_origin_error(self):
        for account in ('account1','account2','account3'):
            entry={'stage':'challenge_entry','stage_id':'rta_open_world','verified':True,'controls':{'entry':[1,2]}}
            unknown={'stage':'unknown','stage_id':'unknown','verified':False}
            r=self.runner([entry,entry,unknown,unknown,unknown,StopIteration],account)
            with patch.object(runtime.time,'sleep'),self.assertRaises(KeyboardInterrupt):r.run()
            r.send.assert_called_once();r.evidence.assert_any_call(None,entry,'observed_stage_or_turn')

    def test_transition_timeout_reports_navigation_not_origin(self):
        r=self.runner([{'stage':'unknown','verified':False}]*3,'account1')
        r.navigate_since=time.monotonic()-runtime.ENTRY_TRANSITION_SECONDS-1
        with patch.object(runtime.time,'sleep'),self.assertRaises(RuntimeError) as e:r.run()
        self.assertIn('입장 화면 이동',str(e.exception))

    def test_unowned_match_screen_still_stops(self):
        r=self.runner([{'stage':'turn','stage_id':'turn:1','verified':True}]*2,'account3')
        with patch.object(runtime.time,'sleep'),self.assertRaises(RuntimeError) as e:r.run()
        self.assertIn('출처',str(e.exception))

if __name__=='__main__':unittest.main()
