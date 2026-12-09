from unittest.mock import patch
import unittest
from swmanager.channel_menu import actions
import test_remote_and_images as fixture
from swmanager.dimension import REGIONS

class UiUxTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.RemoteTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.c=self.f.commands
    def test_menu_buttons_are_bounded_and_queries_do_not_execute(self):
        queries=['메뉴','1번 현황','1번 전투 메뉴','1번 관리 메뉴','1번 충전 메뉴','1번 던전 변경','1번 시험의탑 메뉴','1번 차원 메뉴','1번 차원 정보 메뉴','1번 차원 정보 메뉴 2','1번 차원 전투 메뉴','1번 차원 전투 메뉴 2']
        queries += ['1번 차원 '+v[0]+' 드롭' for v in REGIONS.values()]
        for query in queries:
            reply=self.c.handle('owner',query);template=reply['template']
            self.assertLessEqual(len(template['outputs']),3,query)  # Kakao skill limit (11-28 home added a 3rd card)
            for output in template['outputs']:
                card=output['textCard']
                self.assertGreater(len(card['buttons']),0,query)
                self.assertLessEqual(len(card['buttons']),3,query)
            self.assertLessEqual(len(template['quickReplies']),6,query)  # design 11 (11-17): quick replies <= 6
            for action in actions(reply):
                self.assertEqual(action['action'],'message')
                self.assertLessEqual(len(action['label']),14,(query,action['label']))
        self.assertEqual(self.c.db.execute('SELECT count(*) FROM commands').fetchone()[0],0)
        self.assertFalse(self.f.f.adb.taps)
    def test_drop_lookup_uses_saved_data_and_start_has_explicit_label(self):
        reply=self.c.handle('owner','1번 차원 인페라스 드롭')
        by_label={a['label']:a['messageText'] for a in actions(reply)}
        self.assertEqual(by_label['이 지역 30회 시작'],'1번 차원 인페라스 시작')
        self.assertNotIn('재수집',str(actions(reply)));self.assertNotIn('충전',str(actions(reply)))
        self.assertEqual(self.c.db.execute('SELECT count(*) FROM commands').fetchone()[0],0)
    def test_six_regions_visible_together_for_start_and_saved_rune_lookup(self):
        from swmanager.remote import parse_command
        for number in (2,3):
            worker,_,_=self.f.f.worker(f'account{number}');worker.name=f'{number}번 계정';self.f.m.workers.append(worker)
        for number in (1,2,3):
            for suffix in ('전투 메뉴','전투 메뉴 2','정보 메뉴','정보 메뉴 2'):
                for alias in ('차원','차원던전'):
                    reply=self.c.handle('owner',f'{number}번 {alias} {suffix}')
                    buttons=[b for o in reply['template']['outputs'] for b in o['textCard']['buttons']]
                    self.assertEqual(len(buttons),6)
                    self.assertEqual(len({b['messageText'] for b in buttons}),6)
                    for (key,(name,_)),button in zip(REGIONS.items(),buttons):
                        self.assertIn(name,button['label'])
                        if suffix.startswith('전투'):self.assertEqual(parse_command(button['messageText']),(f'account{number}','dimension:'+key))
                        else:self.assertTrue(button['messageText'].endswith(' 드롭'))
                    self.assertNotIn('다음 지역',str(reply));self.assertNotIn('이전 지역',str(reply))
        self.assertEqual(self.c.db.execute('SELECT count(*) FROM commands').fetchone()[0],0)
        self.assertFalse(self.f.f.adb.taps)
        self.assertIn('차원던전',str(self.c.handle('owner','1번 전투 메뉴')))
        self.assertNotIn('차원 고대 가디언',str(self.c.handle('owner','1번 전투 메뉴')))

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_charge_is_explicitly_scoped_and_keeps_price_visible(self):
        menu=self.c.handle('owner','1번 충전 메뉴')
        self.assertIn('90',str(menu));self.assertIn('300',str(menu))
        self.assertTrue(all(a['messageText'].startswith('1번 ') for a in actions(menu)))
        self.assertEqual(self.c.db.execute('SELECT count(*) FROM commands').fetchone()[0],0)
