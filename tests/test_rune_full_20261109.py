"""2026-11-09 20:31 account2: 죽던 30회 ended at 23/30 with
'룬 인벤토리 공간이 부족해 연속 전투가 종료되었습니다.' The result screen matched no
finish message, so the account paused as an unknown screen ('게임 화면 확인 필요').
User: show it as rune cleanup instead.
"""
import time
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer, Observation
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
SHOT = ROOT / 'evidence/rune-full-20261109/account2-rune-full.png'


class RuneFullRecognitionTests(unittest.TestCase):
    def test_live_result_is_rune_inventory_full_on_every_profile(self):
        image = Image.open(SHOT).convert('RGB')
        for account in (1, 2, 3):
            o = Recognizer(ROOT / f'profiles/account{account}.json').recognize(image)
            self.assertEqual((o.state, o.facts.get('rune_full')), ('finished', 'true'), account)


class RuneFullEngineTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.rec.profile['size']=[32,32]

    def test_full_result_requests_selected_sale_then_home_management(self):
        for t in (0,1,2):self.f.screen('finished', {'rune_full':'true','energy':'350'},t)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.w.activity.task['goal'],'rune_inventory_manage')
        self.assertTrue(self.w.remote_ticket['home_only'])
        self.assertEqual(self.w.last_action,'open_sell')

    def test_old_inventory_pause_recovers_to_audited_settlement(self):
        w = self.w
        w.pause('rune_inventory_full');w.next_recovery_check=0
        self.f.rec.observation=Observation('finished',{'rune_full':'true','energy':'350'}, {})
        for t in (100,200):w.check_recovery(t)
        self.assertFalse(w.paused.is_set())
        self.assertEqual(self.f.adb.taps, [])


class RuneFullCardTests(unittest.TestCase):
    def test_card_says_rune_cleanup(self):
        from swmanager.reports import readable_summary
        s ={'id': 'account2', 'name': 'account2', 'state': 'rune_inventory_full', 'paused': True,
             'reason': 'rune_inventory_full', 'dungeon': 'death', 'energy': 346, 'wings': 1,
             'last_seen': time.time(), 'progress': {'count': 23, 'total': 30, 'updated': time.time()}}
        c = readable_summary(s)
        self.assertEqual((c['headline'], c['badge']), ('룬 정리 필요', '룬 정리'))
        self.assertNotIn('게임 화면 확인', c['headline'])
        self.assertIn('룬 인벤토리', c['detail'])


if __name__ == '__main__':
    unittest.main()
