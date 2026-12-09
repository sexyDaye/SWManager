import json,sqlite3,tempfile,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image
from swmanager.challenge import ChallengeService,ManagedOwner,Stopped,menu
from swmanager.remote import RemoteCommands,parse_command
from swmanager.channel_menu import home,account_branch,actions
from swmanager.channel_tools import handle
from swmanager.reports import readable_summary
from rta_challenge.session import Session

ROOT=Path(__file__).resolve().parents[1]
class MemoryStore:
    def __init__(self):self.flags={}
    def flag(self,a,n,v=None):
        if v is not None:self.flags[a,n]=json.loads(json.dumps(v))
        return self.flags.get((a,n))
    def unresolved(self,a):return []

class Controls(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=MemoryStore();self.workers=[]
        for n,name in ((1,'다에'),(2,'옥절'),(3,'희옥')):
            w=SimpleNamespace(id='account'+str(n),name=name,account={'summoner_name':name},
                cfg={'data_dir':self.temp.name,'_config_path':str(ROOT/'manager-config.json'),'input_backend':'mumu_direct'},
                emergency=threading.Event(),stop=threading.Event(),paused=threading.Event(),control=threading.RLock(),store=self.store,operation=None)
            w.device=SimpleNamespace(desktop=SimpleNamespace(emergency_pressed=lambda:False),observe=lambda:Image.open(ROOT/'qa-native/challenge-20261118/lobby.png'))
            w.pause=Mock(side_effect=lambda reason,w=w:(w.paused.set(),self.store.flag(w.id,'manual_pause',reason)))
            w.resume=Mock(side_effect=lambda w=w:w.paused.clear());w.start_remote=Mock()
            w.challenge=ChallengeService(w);w.status=lambda w=w:{'id':w.id,'name':w.name,'summoner_name':w.name,'paused':w.paused.is_set(),'state':'unknown','challenge':w.challenge.summary()}
            self.workers.append(w)
        self.manager=SimpleNamespace(workers=self.workers,emergency=threading.Event(),cfg={})
        self.commands=RemoteCommands.__new__(RemoteCommands);self.commands.manager=self.manager;self.commands.lock=threading.RLock()
        self.commands.db=sqlite3.connect(':memory:',isolation_level=None)
        self.commands.db.execute('create table commands(id text,owner text,account text,action text,expires real,status text,detail text)')
        self.addCleanup(self.commands.db.close)
    def test_strict_individual_commands_all_accounts(self):
        for n in (1,2,3):
            self.assertEqual(parse_command(f'{n}번 챌린지 시작'),('account'+str(n),'challenge:start'))
            self.assertEqual(parse_command(f'{n}번 월드아레나 챌린지 중지'),('account'+str(n),'challenge:stop'))
        with self.assertRaises(ValueError):parse_command('4번 챌린지 시작')
    def test_menus_are_read_only_and_expose_individual_and_all_controls(self):
        for w in self.workers:
            texts={a['messageText'] for a in actions(menu(w))}
            n=w.id[-1];self.assertIn(n+'번 챌린지 시작',texts);self.assertIn(n+'번 챌린지 중지',texts)
            self.assertFalse(w.challenge.active);w.start_remote.assert_not_called()
        texts={a['messageText'] for a in actions(home())}
        self.assertIn('전체 챌린지 시작',texts);self.assertIn('전체 챌린지 중지',texts)
        self.assertLessEqual(len(home()['template']['outputs']),3)
        self.assertLessEqual(len(account_branch('2','전투')['template']['outputs']),3)
    def test_all_start_and_stop_only_queue_explicit_requests(self):
        handle(self.commands,'owner','전체 챌린지 시작')
        self.assertEqual(self.commands.db.execute("select count(*) from commands where action='challenge:start' and status='queued'").fetchone()[0],3)
        handle(self.commands,'owner','전체 챌린지 중지')
        self.assertEqual(self.commands.db.execute("select count(*) from commands where action='challenge:start' and status='queued'").fetchone()[0],0)
        self.assertEqual(self.commands.db.execute("select count(*) from commands where action='challenge:stop' and status='queued'").fetchone()[0],3)
        for w in self.workers:w.start_remote.assert_not_called()
    def test_no_duplicate_start_and_new_activity_supersedes_queued_start(self):
        self.assertTrue(self.commands.queue_command('owner','account2','challenge:start')[1])
        self.assertFalse(self.commands.queue_command('other','account2','challenge:start')[1])
        self.commands.queue_command('owner','account2','dungeon:death')
        self.assertEqual(self.commands.db.execute("select status from commands where action='challenge:start'").fetchone()[0],'cancelled')
    def test_start_then_stop_then_start_has_no_recent_success_lockout(self):
        self.commands.queue_command('owner','account2','challenge:start')
        self.commands.db.execute("update commands set status='succeeded'")
        self.assertTrue(self.commands.queue_command('owner','account2','challenge:start')[1])
    def test_oxjeol_request_never_touches_other_accounts(self):
        w=self.workers[1]
        with patch.object(w.challenge,'activate') as activate:w.challenge.request('c',Mock());activate.assert_called_once()
        for other in (self.workers[0],self.workers[2]):
            other.pause.assert_not_called();other.resume.assert_not_called();other.start_remote.assert_not_called()
    def test_emergency_rejects_even_explicit_start(self):
        w=self.workers[1];w.emergency.set()
        with self.assertRaises(ValueError):w.challenge.request()
        w.pause.assert_not_called()
    def test_next_request_is_persisted_and_does_not_take_input_before_match_end(self):
        w=self.workers[1];s=w.challenge;s.task={'enabled':True};s.thread=SimpleNamespace(is_alive=lambda:True)
        done=Mock();self.assertTrue(s.defer('c','world_boss',done))
        self.assertTrue(s.task['stop_requested']);self.assertEqual(s.task['next_request']['action'],'world_boss')
        w.start_remote.assert_not_called();done.assert_not_called()
        s.stop();self.assertIsNone(s.next_request);done.assert_called_once()
    def test_managed_owner_obeys_current_account_and_new_stop(self):
        w=self.workers[1];self.store.flag(w.id,'manual_pause','challenge_owned');owner=ManagedOwner(w.challenge)
        self.store.flag('account1','manual_pause',False);owner.check()
        self.store.flag(w.id,'manual_pause','user_pause')
        with self.assertRaises(Stopped):owner.check()
    def test_continuous_request_can_exceed_thirty_without_resetting_results(self):
        s=Session(Path(self.temp.name)/'continuous.json','account2',None)
        for i in range(35):s.reserve(lives=3);s.settle('victory');s.lobby()
        self.assertEqual(len(s.data['matches']),35);self.assertFalse(s.complete)
    def test_status_prioritizes_challenge_over_background_energy_wait(self):
        s={'id':'account2','name':'옥절','summoner_name':'옥절','state':'unknown','paused':True,
           'energy_hold':True,'reason':'challenge_owned','challenge':{'enabled':True,'phase':'turn','played':42,'wins':20,'losses':22}}
        c=readable_summary(s);self.assertIn('챌린지',c['title']);self.assertIn('42판',c['headline']);self.assertEqual(c['tone'],'good')
        s['challenge']['phase']='waiting_reset';self.assertEqual(readable_summary(s)['badge'],'초기화 대기')
    def test_normal_end_dispatches_deferred_request_only_after_owner_released(self):
        w=self.workers[1];s=w.challenge;s.task={'enabled':True};s.next_request=('c','arena',Mock(),False)
        self.store.flag(w.id,'manual_pause','challenge_owned')
        with patch('rta_challenge.runtime.Runner') as runner,patch('rta_local.entry.LobbyEntry'):
            runner.return_value.run.return_value=None;s.run()
        self.assertFalse(s.active);w.resume.assert_called_once();w.start_remote.assert_called_once()
        self.assertFalse(self.store.flag(w.id,'manual_pause'))
    def test_deferred_swc_start_from_finishing_challenge_thread_starts_swc_all_accounts(self):
        # 2026-11-21 07:30: the scheduled swc:start waited for the challenge match,
        # then the finishing challenge thread found itself 'alive' and dropped it.
        for w in self.workers:
            s=w.challenge;s.task={'enabled':True,'mode':'challenge','continuous':True}
            self.store.flag(w.id,'manual_pause','challenge_owned')
            done=Mock();s.next_request=('cid-'+w.id,'swc:start',done,False)
            w.start_remote=Mock(side_effect=lambda cid,action,cb,channel_repeat=False,s=s:s.request(cid,cb,mode='swc'))
            with patch('rta_challenge.runtime.Runner') as runner,patch('rta_local.entry.LobbyEntry'):
                runner.return_value.run.return_value=None;runner.return_value.exhausted=False
                first=threading.Thread(target=s.run);s.thread=first;first.start();first.join(5)
                self.assertIsNot(s.thread,first,w.id)
                s.thread.join(5)
            done.assert_called_once()
            self.assertEqual(done.call_args[0][1],'succeeded');self.assertIn('SWC',done.call_args[0][2])
            self.assertEqual(s.mode,'swc');self.assertEqual(runner.call_args.kwargs.get('mode'),'swc')

    def test_deferred_switch_is_logged_when_taken_and_started(self):
        # 2026-11-22 16:08 account2: Challenge pressed during SWC waited for the match
        # with no trace (user: "no response").
        w=self.workers[0];s=w.challenge
        s.task={'enabled':True,'mode':'swc','continuous':True}
        s.thread=SimpleNamespace(is_alive=lambda:True)
        with self.assertLogs('swmanager','INFO') as logs:
            self.assertTrue(s.defer('cid-x','challenge:start',Mock()))
        self.assertTrue(any('challenge:start request cid-x received during swc' in l for l in logs.output))

if __name__=='__main__':unittest.main()
