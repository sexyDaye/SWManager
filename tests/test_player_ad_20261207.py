"""2026-12-07 10:11: the MuMu player ad ('광고 제거' + '×' at the top right, an ad with '다운로드') covered the
title screen of all three accounts and held the login (user: "지금 광고뜬거는 플레이어 광고인데 최초 실행할때만
뜨거든 ? 그때 닫기누르는 로직추가해"). Only '×' is pressed; '광고 제거' and '다운로드' never are."""
import itertools,tempfile,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
from swmanager.startup import StartupVision
from swmanager.startup_login import run,LOGIN_ACTIONS,CLOSE_ACTIONS

ROOT=Path(__file__).resolve().parents[1]
FRAMES={a:ROOT/f'qa-native/player-ad-20261207/frames/{a}-ad.png' for a in ('account1','account2','account3')}
REMOVE_BOX=(1503,121,1622,160)       # '광고 제거' at 1920x1080 (purchase): never touched
DOWNLOAD_BOX=(740,785,1185,870)      # the ad's '다운로드'
CLOSE_BOX=(1636,121,1676,160)


class Recognition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.v=StartupVision(ROOT/'profiles')

    def test_each_account_frame_at_device_resolutions(self):
        for account,path in FRAMES.items():
            frame=Image.open(path).convert('RGB')
            for size in ((1920,1080),(1600,900),(1280,720)):
                with self.subTest(account=account,size=size):
                    f=self.v.facts(frame.resize(size,Image.Resampling.LANCZOS))
                    self.assertEqual(f.get('startup_action'),'startup_player_ad_close')
                    x,y=(round(f['startup_xy'][i]*(1920,1080)[i]/(1000,562)[i]) for i in range(2))
                    self.assertTrue(CLOSE_BOX[0]<=x<=CLOSE_BOX[2] and CLOSE_BOX[1]<=y<=CLOSE_BOX[3],(x,y))
                    self.assertFalse(REMOVE_BOX[0]<=x<=REMOVE_BOX[2])

    def test_both_chrome_anchors_are_needed(self):
        frame=Image.open(FRAMES['account2']).convert('RGB')
        for box in (REMOVE_BOX,CLOSE_BOX):
            im=frame.copy();ImageDraw.Draw(im).rectangle(box,fill=(20,20,30))
            self.assertNotEqual(self.v.facts(im).get('state'),'startup_player_ad',box)

    def test_close_is_a_repeatable_login_close_action(self):
        self.assertIn('startup_player_ad_close',LOGIN_ACTIONS);self.assertIn('startup_player_ad_close',CLOSE_ACTIONS)


class LoginClosesPlayerAd(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.home=Image.new('RGB',(1920,1080),'red');self.taps=[]
        self.stop=SimpleNamespace(wait=lambda seconds:False);self.cfg={'data_dir':self.temp.name}

    def worker(self,account):
        facts=lambda image:{'state':'dungeon_home','menu':'basic'} if image is self.home else {}
        return SimpleNamespace(id=account,account={'id':account},control=threading.RLock(),history=[],
                               daily_startup={'run_id':'test'},rec=SimpleNamespace(startup=StartupVision(ROOT/'profiles'),
                               navigation=SimpleNamespace(facts=facts)))

    def test_all_three_accounts_press_only_the_x_once_and_go_on(self):
        for account,path in FRAMES.items():
            with self.subTest(account=account):
                frames=[Image.open(path).convert('RGB'),self.home];state={'i':0};taps=[]
                def tap(xy):taps.append(xy);state['i']+=1
                t=SimpleNamespace(connect=lambda:None,capture=lambda:frames[state['i']],tap=tap)
                w=self.worker(account);counter=itertools.count()
                with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
                    run(w,self.cfg,lambda:True,Mock(),self.stop,transport=t)
                self.assertEqual(len(taps),1);x,y=taps[0]
                self.assertTrue(CLOSE_BOX[0]<=x<=CLOSE_BOX[2] and CLOSE_BOX[1]<=y<=CLOSE_BOX[3],taps)
                self.assertFalse(DOWNLOAD_BOX[0]<=x<=DOWNLOAD_BOX[2] and DOWNLOAD_BOX[1]<=y<=DOWNLOAD_BOX[3])
                self.assertEqual(w.state,'dungeon_home')
                self.assertTrue((Path(self.temp.name)/f'startup-login-evidence/{account}/test/startup_player_ad_close-1.png').exists())


class ArenaWeeklyReward(unittest.TestCase):
    """2026-12-07 10:24 (Monday) 다에·희옥: the weekly '아레나 보상' popup after login was an unknown screen."""
    @classmethod
    def setUpClass(cls):
        from swmanager.dungeons import Navigation
        cls.nav=Navigation(ROOT/'profiles')

    def test_recognized_for_both_accounts_and_confirm_is_pressed(self):
        for account in ('account1','account3'):
            frame=Image.open(ROOT/f'qa-native/player-ad-20261207/frames/{account}-arena-weekly.png').convert('RGB')
            for size in ((1920,1080),(1280,720)):
                with self.subTest(account=account,size=size):
                    f=self.nav.facts(frame.resize(size,Image.Resampling.LANCZOS),promotion_only=True)
                    self.assertEqual(f.get('overlay'),'arena_weekly_reward')
                    self.assertEqual(f['close_xy'],[500,428])                     # '확인'

    def test_player_ad_is_not_the_weekly_reward_and_each_anchor_is_needed(self):
        for path in FRAMES.values():
            self.assertNotEqual(self.nav.facts(Image.open(path).convert('RGB'),promotion_only=True).get('overlay'),
                                'arena_weekly_reward')
        frame=Image.open(ROOT/'qa-native/player-ad-20261207/frames/account1-arena-weekly.png').convert('RGB')
        for box in ((845,108,1075,148),(790,520,1135,560),(905,800,1015,845)):    # title / label / button
            im=frame.copy();ImageDraw.Draw(im).rectangle(box,fill=(60,40,30))
            self.assertNotEqual(self.nav.facts(im,promotion_only=True).get('overlay'),'arena_weekly_reward',box)


if __name__=='__main__':unittest.main()
