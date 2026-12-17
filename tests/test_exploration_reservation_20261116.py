import time,unittest
from pathlib import Path
from PIL import Image,ImageDraw
from tests.test_exploration import ExplorationFlow
from swmanager.vision import Recognizer,Observation
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

ROOT=Path(__file__).resolve().parents[1]
class ReservationTests(unittest.TestCase):
    def test_actual_dialog_all_accounts_and_missing_anchors(self):
        im=Image.open(ROOT/'qa-native/tower-all-20261115/account1-continue-popup-20261116.png').convert('RGB')
        for account in ('account1','account2','account3'):
            r=Recognizer(ROOT/f'profiles/{account}.json')
            for size in ((1000,562),(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'exploration_reservation')
                self.assertEqual(o.facts['remember_state'],'unchecked')
            for box in ((260,164,743,226),(420,280,614,304),(355,354,463,394),(535,354,637,394)):
                bad=im.resize((1000,562),Image.Resampling.LANCZOS)
                ImageDraw.Draw(bad).rectangle(box,fill='black')
                self.assertNotEqual(r.recognize(bad).state,'exploration_reservation')
            running=Image.open(ROOT/'qa-native/tower-all-20261115/account1-reservation-after-20261116.png').convert('RGB')
            o=r.recognize(running)
            self.assertEqual(o.state,'exploration_running');self.assertTrue(o.facts['repeat_paused'])
            for box in ((74,62,190,91),(714,166,882,199),(640,434,959,489),(917,60,954,98)):
                bad=running.resize((1000,562),Image.Resampling.LANCZOS)
                ImageDraw.Draw(bad).rectangle(box,fill='black')
                self.assertFalse(r.exploration.facts(bad,bad).get('repeat_paused'))
            active=Image.open(ROOT/'qa-native/tower-all-20261115/account1-exploration-current-20261116.png').convert('RGB')
            self.assertEqual(r.recognize(active).state,'exploration_running')
    def test_seven_day_label_dialog_all_accounts(self):
        # 2026-12-17 09:39 account1: the box label is now '7일간 다시 보지 않기'; the old label anchor never matched,
        # the dialog read 'unknown' and the start paused (exploration_start_unverified).
        im=Image.open(ROOT/'tests/fixtures/exploration-reservation-20261217/dae-reservation-7d.png').convert('RGB')
        for account in ('account1','account2','account3'):
            r=Recognizer(ROOT/f'profiles/{account}.json')
            for size in ((1000,562),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'exploration_reservation')
                self.assertEqual(o.facts['remember_state'],'unchecked')
            for box in ((260,164,743,226),(420,280,614,304),(355,354,463,394),(535,354,637,394)):
                bad=im.resize((1000,562),Image.Resampling.LANCZOS)
                ImageDraw.Draw(bad).rectangle(box,fill='black')
                self.assertNotEqual(r.recognize(bad).state,'exploration_reservation')
    def worker(self,account):
        f=ExplorationFlow();f.setUp();self.addCleanup(f.doCleanups)
        f.c.task.update(start_sent=True,start_at=time.time(),verified_restart_target=True)
        return f
    def test_tick_then_confirm_once_and_keep_start_intent(self):
        for a in ('account1','account2','account3'):
            f=self.worker(a)
            facts={'confirmed':True,'remember_state':'unchecked','remember_xy':[399.5,292.5],'xy':[413,373],'cancel_xy':[587,373]}
            self.assertEqual(f.step('exploration_reservation',facts),'check_exploration_reservation_today')
            n=len(f.fx.adb.taps);f.step('exploration_reservation',facts);self.assertEqual(len(f.fx.adb.taps),n)
            facts=dict(facts,remember_state='checked')
            self.assertEqual(f.step('exploration_reservation',facts),'confirm_exploration_reservation')
            self.assertGreaterEqual(f.c.task['start_at'],f.c.task['reservation_at'])
            n=len(f.fx.adb.taps);f.step('exploration_reservation',facts);self.assertEqual(len(f.fx.adb.taps),n)
            self.assertTrue(f.c.task['start_sent'])
            f.c.read_remaining=lambda image:{'remaining_seconds':28800}
            f.step('exploration_running',{'xy':[933,81],'repeat_paused':True})
            self.assertEqual(f.w.last_action,'fold_exploration_running')
            self.assertTrue(f.c.timer()['repeat'])
    def test_changed_frame_and_unowned_dialog_never_reserve(self):
        f=self.worker('all');facts={'confirmed':True,'remember_state':'checked','xy':[413,373],'cancel_xy':[587,373]}
        f.c.task.pop('start_sent');self.assertEqual(f.step('exploration_reservation',facts),'cancel_exploration_reservation')
        f=self.worker('fresh');o=Observation('exploration_reservation',facts,{})
        f.fx.rec.observation=Observation('unknown',{},{});f.w.streak=2
        f.c.tick(o,100);self.assertFalse(f.fx.adb.taps);self.assertFalse(f.c.task.get('reservation_sent'))
    def test_recovery_respects_manual_stop(self):
        f=self.worker('recover');facts={'confirmed':True,'remember_state':'unchecked'}
        o=Observation('exploration_reservation',facts,{});f.fx.rec.observation=o
        f.w.pause('exploration_start_unverified');f.w.store.flag(f.w.id,'manual_pause',True)
        self.assertFalse(f.c.recover(o));f.w.store.flag(f.w.id,'manual_pause',False)
        self.assertTrue(f.c.recover(o));self.assertFalse(f.w.paused.is_set());self.assertFalse(f.fx.adb.taps)
    def test_running_recovers_old_start_timeout_only_after_fresh_proof(self):
        for account in ('account1','account2','account3'):
            for guard in ('none','changed','manual','purchase','emergency'):
                f=self.worker(account);f.c.task['start_at']=time.time()-900
                o=Observation('exploration_running',{'xy':[934,80]},{});f.fx.rec.observation=o
                f.w.pause('exploration_start_unverified')
                if guard=='changed':f.fx.rec.observation=Observation('unknown',{}, {})
                if guard=='manual':f.w.store.flag(f.w.id,'manual_pause',True)
                if guard=='purchase':f.w.operation='unresolved'
                if guard=='emergency':f.w.emergency.set()
                self.assertEqual(f.c.recover(o),guard=='none',(account,guard))
                self.assertEqual(f.w.paused.is_set(),guard!='none')
                self.assertFalse(f.fx.adb.taps)
