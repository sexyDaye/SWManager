"""2026-12-03 08:29 morning: all three accounts stayed paused (orphaned replay-study pause) and 다에·희옥 logins
failed on a bare TimeoutExpired. qa-native/startup-stall-20261203/REPORT.md, design 19 (2026-12-03 절)."""
import itertools,json,sqlite3,subprocess,tempfile,threading,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image
from rta_local.device import InputUncertain
from swmanager.startup import StartupVision
from swmanager.startup_login import run
from swmanager.mumu_launcher import LaunchError
from swmanager import replay_study

ROOT=Path(__file__).resolve().parents[1]


class TransientLoginRead(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.home=Image.new('RGB',(1000,562),'red')
        self.frames=[Image.open(ROOT/'qa-native/startup-20261028'/name).convert('RGB').resize((1000,562))
                     for name in ('notice-checked.png','title.png','mail-two.png')]+[self.home]
        self.index=0;self.taps=[];self.fail=[]
        self.transport=SimpleNamespace(connect=lambda:None,capture=self.capture,tap=self.tap)
        self.stop=SimpleNamespace(wait=lambda seconds:False)
        self.w=SimpleNamespace(id='account3',account={'id':'account3'},control=threading.RLock(),
              history=[],daily_startup={'run_id':'test'},rec=SimpleNamespace(startup=StartupVision(ROOT/'profiles'),
              navigation=SimpleNamespace(facts=lambda image:{'state':'dungeon_home','menu':'basic'} if image is self.home else {})))
        self.cfg={'data_dir':self.temp.name}

    def capture(self):
        if self.fail:
            exc=self.fail.pop(0)
            if exc is not None:raise exc
        return self.frames[self.index]

    def tap(self,xy):self.taps.append(xy);self.index+=1

    def login(self):
        counter=itertools.count()
        with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
            run(self.w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport)

    def test_one_slow_read_no_longer_ends_the_login(self):
        # 희옥 08:34:12: a read ran over after the mail/promotion closes -> the login used to fail.
        self.fail=[subprocess.TimeoutExpired(['adb','exec-out','screencap'],5),None,None,
                   TimeoutError('ocr'),None,None,None,subprocess.TimeoutExpired(['powershell'],8)]
        self.login()
        self.assertEqual(self.taps,[(756,440),(500,480),(904,84)])
        self.assertEqual(self.w.state,'dungeon_home')

    def test_ten_failed_reads_in_a_row_still_stop(self):
        self.fail=[subprocess.TimeoutExpired(['adb'],5)]*10
        with self.assertRaises(LaunchError):self.login()
        self.assertEqual(self.taps,[])

    def test_uncertain_input_is_never_retried(self):
        self.fail=[InputUncertain('uncertain')]
        with self.assertRaises(InputUncertain):self.login()

    def test_unexpected_errors_still_raise(self):
        self.fail=[KeyError('x')]
        with self.assertRaises(KeyError):self.login()


class OrphanReplayPause(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'data-runtime').mkdir()
        patcher=patch.object(replay_study,'ROOT',self.root);patcher.start();self.addCleanup(patcher.stop)
        for name in ('_alive','_process_running'):
            p=patch.object(replay_study,name,return_value=False);p.start();self.addCleanup(p.stop)
        db=sqlite3.connect(self.root/'data-runtime/remote.sqlite3')
        db.execute('CREATE TABLE commands(id TEXT PRIMARY KEY, owner TEXT, account TEXT, action TEXT, expires REAL, status TEXT, detail TEXT)')
        db.commit();db.close()
        (self.root/'data-runtime/runtime.log').write_text(
            '2026-12-02 23:28:30,062 WARNING account1 paused: user_pause\n'
            '2026-12-02 23:07:30,062 WARNING account2 paused: user_pause\n',encoding='utf8')
        for a in ('account1','account2','account3'):
            self.state(a,'recording','2026-12-03 00:13:05')
            self.command(a,'local-replay-study','pause',time.mktime((2026,12,2,23,6,48,0,0,-1)))

    def state(self,account,state,updated):
        (self.root/'data-runtime'/('replay-study-%s.json'%account)).write_text(json.dumps(
            {'account':account,'state':state,'detail':'녹화 중','updated':updated,'pid':27768,'recorded':325}),encoding='utf8')

    def command(self,account,owner,action,created):
        db=sqlite3.connect(self.root/'data-runtime/remote.sqlite3')
        db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)',(owner+action+account+str(created),owner,account,action,created+300,'succeeded',''))
        db.commit();db.close()

    def test_all_three_accounts_from_last_night_are_orphaned(self):
        for a in ('account1','account2','account3'):
            self.assertTrue(replay_study.orphan_pause(a),a)
            replay_study.mark_orphan_stopped(a,replay_study.orphan_pause(a))
            self.assertEqual(json.loads((self.root/'data-runtime'/('replay-study-%s.json'%a)).read_text(encoding='utf8'))['state'],'stopped')
            self.assertIsNone(replay_study.orphan_pause(a))

    def test_running_process_keeps_the_pause(self):
        with patch.object(replay_study,'_alive',return_value=True):
            self.assertIsNone(replay_study.orphan_pause('account1'))
        with patch.object(replay_study,'_process_running',return_value=True):
            self.assertIsNone(replay_study.orphan_pause('account1'))

    def test_user_pause_after_the_study_is_kept(self):
        # A later Kakao/remote pause by the owner.
        self.command('account2','kakao-owner','pause',time.mktime((2026,12,3,7,0,0,0,0,-1)))
        self.assertIsNone(replay_study.orphan_pause('account2'))
        # A later pause logged after the run stopped updating (dashboard button).
        with open(self.root/'data-runtime/runtime.log','a',encoding='utf8') as fh:
            fh.write('2026-12-03 07:30:00,000 WARNING account3 paused: user_pause\n')
        self.assertIsNone(replay_study.orphan_pause('account3'))
        self.assertTrue(replay_study.orphan_pause('account1'))

    def test_finished_or_resumed_runs_are_not_touched(self):
        self.state('account1','done','2026-12-03 00:13:05')
        self.assertIsNone(replay_study.orphan_pause('account1'))
        self.command('account2','local-replay-study','resume',time.mktime((2026,12,2,23,50,0,0,0,-1)))
        self.assertIsNone(replay_study.orphan_pause('account2'))


class ReleaseInManager(unittest.TestCase):
    def test_release_resumes_only_paused_idle_accounts(self):
        from swmanager.daily_startup import DailyStartup
        class Store:
            def __init__(self,v):self.v=v
            def flag(self,account,name,value=None):return self.v if name=='manual_pause' else None
        workers=[SimpleNamespace(id=a,store=Store(p),boot_preparing=False,daily_startup={'phase':'ready_paused'})
                 for a,p in (('account1','user_pause'),('account2','user_pause'),('account3',False))]
        resumed=[]
        manager=SimpleNamespace(workers=workers,resume_worker=lambda w:resumed.append(w.id))
        s=DailyStartup.__new__(DailyStartup)
        s.manager=manager;s.lock=threading.RLock();s.busy={'account2'};s.update=Mock()
        with patch.object(replay_study,'orphan_pause',return_value={'state':'recording','updated':'x'}) as orphan, \
             patch.object(replay_study,'mark_orphan_stopped') as mark:
            s.release_replay_orphans(now=0)
            self.assertEqual(resumed,['account1'])
            orphan.assert_called_once_with('account1');mark.assert_called_once()
            s.release_replay_orphans(now=30)   # next check only after 60 s
            self.assertEqual(resumed,['account1'])


if __name__=='__main__':unittest.main()
