"""User 2026-11-13: Dimension Arena — always the 11-point (middle) opponent until
the purple wings are 0; available to all three accounts from the manager and
KakaoTalk. Screens: qa-native/dimension-arena-20261113 (account1)."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Observation, Recognizer
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / 'qa-native/dimension-arena-20261113'


class Vision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DIR.exists():
            raise unittest.SkipTest('captured frames are required')
        cls.r = Recognizer(ROOT / 'profiles/account1.json')

    def see(self, name):
        return self.r.recognize(Image.open(DIR / f'{name}.png').convert('RGB'))

    def test_screens_only_while_enabled(self):
        self.r.darena.enabled = True
        try:
            expected = {'02-after-arena-tap': 'darena_choice', '03-dim-lobby': 'darena_lobby',
                        '04-match-list': 'darena_list', '10-match-list2': 'darena_list',
                        '05-after-fight-tap': 'darena_prep', '06-battle': 'darena_battle',
                        '07-battle-auto': 'darena_battle', '08-battle-later': 'darena_result',
                        '09-after-victory-tap': 'darena_lobby'}
            for name, state in expected.items():
                self.assertEqual(self.see(name).state, state, name)
            self.assertEqual(self.see('03-dim-lobby').facts['darena_wings'], 4)
            self.assertEqual(self.see('09-after-victory-tap').facts['darena_wings'], 3)
            self.assertFalse(self.see('06-battle').facts['auto'])
            self.assertTrue(self.see('07-battle-auto').facts['auto'])
            self.assertTrue(self.see('08-battle-later').facts['victory'])
            self.assertEqual(self.see('00-home').state, 'dungeon_home')
        finally:
            self.r.darena.enabled = False
        self.assertFalse(self.see('03-dim-lobby').state.startswith('darena_'))   # off: never claimed


class Flow(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.c = self.w.dimension_arena; self.results = []

    def step(self, state, facts, now):
        o = Observation(state, facts, {}); self.w.rec.observation = o; self.w.streak = 2
        return self.c.tick(o, now)

    def test_request_fights_the_leftmost_card_until_wings_are_zero_then_returns(self):
        self.w.start_remote('c1', 'dimension_arena', lambda *a: self.results.append(a))
        self.assertTrue(self.c.active)
        self.step('darena_choice', {}, 0); self.assertEqual(self.w.last_action, 'darena_choose')
        self.step('darena_lobby', {'darena_wings': 2}, 2); self.assertEqual(self.w.last_action, 'darena_fight')
        self.step('darena_list', {}, 4); self.assertEqual(self.w.last_action, 'darena_pick_left')
        self.step('darena_prep', {}, 6); self.assertEqual(self.w.last_action, 'darena_start')
        self.step('darena_battle', {'auto': False}, 8); self.assertEqual(self.w.last_action, 'darena_auto')
        self.step('darena_result', {'victory': True}, 10); self.assertEqual(self.w.last_action, 'darena_result_close')
        self.assertEqual((self.c.task['fought'], self.c.task['wins']), (1, 1))
        self.step('darena_lobby', {'darena_wings': 0}, 12); self.assertEqual(self.w.last_action, 'darena_back')
        self.assertFalse(self.step('dungeon_home', {'menu': 'basic'}, 14))
        self.assertFalse(self.c.active)
        self.assertEqual(self.results[-1][1], 'succeeded')
        self.assertIn('1판 1승', self.results[-1][2])

    def test_repeat_or_building_menu_is_cleared_on_empty_ground(self):
        self.c.request('c2', lambda *a: None)
        home = {'menu': 'facility', 'arena_action': 'arena_deselect', 'arena_xy': [218, 420],
                'deselect_xy': [391, 500], 'arena_layout': 'arena_home_basic'}
        self.step('dungeon_home', home, 0)
        self.assertEqual(self.w.last_action, 'darena_deselect')
        self.step('dungeon_home', {'menu': 'basic', 'arena_action': 'arena_world', 'arena_xy': [563, 508],
                                   'arena_layout': 'arena_home_basic'}, 3)
        self.assertEqual(self.w.last_action, 'darena_arena_world')

    def test_kakao_and_command_parsing(self):
        from swmanager.remote import parse_command
        self.assertEqual(parse_command('2번 차원아레나'), ('account2', 'dimension_arena'))
        self.assertEqual(parse_command('3번 차원 아레나 날개소모'), ('account3', 'dimension_arena'))
        from swmanager.channel_menu import account_branch, actions
        texts = [a['messageText'] for a in actions(account_branch('1', '전투'))]
        self.assertIn('1번 차원아레나', texts)


if __name__ == '__main__':
    unittest.main()


class OldUncertainCommands(unittest.TestCase):
    """2026-11-13: '1번 차원아레나' was refused by 'arena' commands left 'uncertain'
    by restarts weeks ago. Old activity uncertainty no longer blocks."""
    def test_old_uncertain_activity_does_not_block_but_purchase_does(self):
        import time
        import test_remote_and_images as remote_fixture
        f = remote_fixture.RemoteTests(); f.setUp(); self.addCleanup(f.doCleanups)
        c = f.commands
        c.db.execute("INSERT INTO commands VALUES('old','x','account1','arena',?,'uncertain','')", (time.time() - 86400 * 9,))
        reply = c.handle('owner', '1번 차원아레나')
        self.assertNotIn('결과 확인이 필요한 명령', str(reply))
        c.db.execute("DELETE FROM commands WHERE action='dimension_arena'")
        c.db.execute("INSERT INTO commands VALUES('buy','x','account1','purchase',?,'uncertain','')", (time.time() - 86400,))
        with self.assertRaisesRegex(ValueError, '결과 확인이 필요한 명령'):
            c.handle('owner', '1번 차원아레나')


class NoticeBoardStray(unittest.TestCase):
    """2026-11-13 account1: a stray village tap opened the '공지사항' board."""
    def test_notice_board_is_closed_by_its_x(self):
        path = ROOT / 'qa-native/stray-20261113/account1-notice-board.png'
        if not path.exists(): self.skipTest('frame required')
        from swmanager.stray_screens import detect
        screen, point = detect(Image.open(path))
        self.assertEqual(screen, 'notice_board')
        self.assertLessEqual(abs(point[0] - 1845), 4)
        self.assertIsNone(detect(Image.open(DIR / '00-home.png')))
