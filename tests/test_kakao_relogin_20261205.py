"""카톡 'N번 재로그인' (2026-12-05, 세 계정 공통 · qa-native/kakao-relogin-20261205/REPORT.md).

폰 로그인으로 PC 게임에 '로그인이 만료되었습니다' 창이 뜬 경우, 카톡 요청으로만
만료 확인 → 그 계정 선택 → 기존 접속 도우미(시작·공지·우편·광고) → 관리 재개.
실제 단말·data-runtime은 건드리지 않는다(가짜 단말·임시 폴더). 실제 캡처 OCR 시험은 Windows OCR이 없으면 건너뜀.
"""
import itertools
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from swmanager import relogin
from swmanager.mumu_launcher import LaunchError
from swmanager.remote import RemoteCommands, command_label, parse_command
from swmanager.startup import StartupVision
from swmanager.startup_login import run

ROOT = Path(__file__).resolve().parents[1]
CAPS = ROOT / 'qa-native/kakao-relogin-20261205'
SIZE = (1920, 1080)


def line(text, x, y, w=200, h=40):
    return {'text': text, 'words': [{'text': text, 'x': x, 'y': y, 'width': w, 'height': h}]}


# 12-05 14:10 옥절 실제 캡처의 OCR 결과 모양(위치는 실제 값)
EXPIRED = [line('우편함', 70, 336, 90), line('로그인이 만료되었습니다.', 713, 364, 494),
           line('다시 로그인해 주십시오.', 715, 427, 490), line('확인', 918, 627, 84, 42),
           line('탐색전투', 1018, 1014, 120), line('53/500', 1770, 36, 110)]
SELECT = [line('로그인할 계정을 선택하세요.', 725, 265, 470), line('다에 (대한민국)', 666, 370, 220),
          line('Hive ID : redcap7', 665, 412, 220, 30), line('옥절 (대한민국)', 664, 505, 220),
          line('Hive ID : tmvlsh', 665, 547, 210, 30), line('@) 다른 계정으로 로그인', 663, 654, 380),
          line('업데이트 정보를 확인하는 중입니다.-', 617, 894, 690)]
BLANK = Image.new('RGB', SIZE)


class ReadScreens(unittest.TestCase):
    def test_expired_popup_taps_only_its_confirm_button(self):
        facts = relogin.read(BLANK, '옥절', EXPIRED)
        self.assertEqual(facts['startup_action'], 'relogin_confirm')
        x, y = facts['startup_xy']                      # 1000×562 좌표
        self.assertTrue(470 <= x <= 510 and 330 <= y <= 345, facts)

    def test_account_select_picks_this_accounts_row_for_every_account(self):
        ys = {}
        for name in ('다에', '옥절'):
            facts = relogin.read(BLANK, name, SELECT)
            self.assertEqual(facts['startup_action'], 'relogin_select', name)
            ys[name] = facts['startup_xy'][1]
        self.assertLess(ys['다에'], ys['옥절'])
        self.assertLess(ys['옥절'], 654 * 562 / 1080)   # '다른 계정으로 로그인' 줄보다 위
        # 목록에 없는 계정(희옥) → 누르지 않음, 읽은 목록만 남김
        facts = relogin.read(BLANK, '희옥', SELECT)
        self.assertNotIn('startup_action', facts)
        self.assertEqual(facts['accounts'], ['다에(대한민국)', '옥절(대한민국)'])

    def test_hive_id_fallback_when_name_is_misread(self):
        lines = [l if l['text'] != '옥절 (대한민국)' else line('옥젤 (대한민국)', 664, 505) for l in SELECT]
        self.assertNotIn('startup_action', relogin.read(BLANK, '옥절', lines))
        facts = relogin.read(BLANK, '옥절', lines, hive_id='tmvlsh')
        self.assertEqual(facts['startup_action'], 'relogin_select')

    def test_other_screens_are_left_to_the_login_helper(self):
        self.assertEqual(relogin.read(BLANK, '옥절', [line('12월 한정! 스페셜 패키지', 295, 114)]), {})
        self.assertEqual(relogin.read(BLANK, '옥절', []), {})

    def test_missing_account_fails_after_three_reads_without_tapping(self):
        w = SimpleNamespace(id='account3', account={'summoner_name': '희옥'}, name='3번 계정')
        extra = relogin.hook(w, ocr=lambda image: SELECT)
        extra(BLANK)
        extra(BLANK)
        with self.assertRaises(LaunchError) as raised:
            extra(BLANK)
        self.assertIn('희옥 없음', str(raised.exception))

    def test_real_captures_with_windows_ocr(self):
        from swmanager.daily_missions import ocr_lines
        images = {n: Image.open(CAPS / (n + '.png')).convert('RGB') for n in ('expired', 'select', 'package-popup')}
        lines = ocr_lines(images['expired'])
        if not lines:
            self.skipTest('Windows OCR unavailable')
        self.assertEqual(relogin.read(images['expired'], '옥절', lines)['startup_action'], 'relogin_confirm')
        select = ocr_lines(images['select'])
        for name in ('다에', '옥절'):
            self.assertEqual(relogin.read(images['select'], name, select)['startup_action'], 'relogin_select')
        self.assertNotIn('startup_action', relogin.read(images['select'], '희옥', select))
        self.assertEqual(relogin.read(images['package-popup'], '옥절', ocr_lines(images['package-popup'])), {})


class Route(unittest.TestCase):
    """만료 → 계정 선택 → 타이틀 → 우편 → 마을: 기존 접속 도우미 루프에 두 화면만 더해진다."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.expired = Image.new('RGB', (1000, 562), 'brown')
        self.select = Image.new('RGB', (1000, 562), 'navy')
        self.home = Image.new('RGB', (1000, 562), 'red')
        real = [Image.open(ROOT / 'qa-native/startup-20261028' / n).convert('RGB').resize((1000, 562))
                for n in ('title.png', 'mail-two.png')]
        self.frames = [self.expired, self.select] + real + [self.home]
        self.index = 0
        self.taps = []
        self.transport = SimpleNamespace(connect=lambda: None, capture=lambda: self.frames[self.index], tap=self.tap)
        self.stop = SimpleNamespace(wait=lambda seconds: False)
        scale = lambda rows: [line(l['text'], l['words'][0]['x'] * 1000 // 1920, l['words'][0]['y'] * 562 // 1080,
                                   l['words'][0]['width'] * 1000 // 1920, l['words'][0]['height'] * 562 // 1080)
                              for l in rows]
        self.ocr = lambda image: (scale(EXPIRED) if image is self.expired else scale(SELECT) if image is self.select else [])
        self.cfg = {'data_dir': self.temp.name}

    def worker(self, name):
        return SimpleNamespace(id='account2', account={'id': 'account2', 'summoner_name': name}, name='2번 계정',
                               control=threading.RLock(), history=[], daily_startup={'run_id': 'test'},
                               rec=SimpleNamespace(startup=StartupVision(ROOT / 'profiles'),
                                                   navigation=SimpleNamespace(facts=lambda image: {'state': 'dungeon_home', 'menu': 'basic'}
                                                                              if image is self.home else {})))

    def tap(self, xy):
        self.taps.append(xy)
        self.index += 1

    def login(self, w):
        counter = itertools.count()
        with patch('swmanager.startup_login.time.monotonic', side_effect=lambda: next(counter)):
            run(w, self.cfg, lambda: True, Mock(), self.stop, transport=self.transport,
                extra=relogin.hook(w, self.ocr), extra_actions=relogin.ACTIONS, run_id='relogin-test')

    def test_expired_to_village_sequence(self):
        w = self.worker('옥절')
        self.login(w)
        self.assertEqual([a for _, a in w.history], ['relogin_confirm', 'relogin_select', 'startup_start', 'startup_mail_close'])
        self.assertEqual(self.taps[2:], [(500, 480), (904, 84)])
        self.assertTrue(262 <= self.taps[1][1] <= 285, self.taps)   # 옥절 줄(다에 줄 ≈203, 다른 계정 ≈340 아님)
        self.assertEqual(w.state, 'dungeon_home')
        self.assertTrue((Path(self.temp.name) / 'startup-login-evidence/account2/relogin-test/ready.png').exists())

    def test_without_extra_hook_the_route_is_unchanged(self):
        w = self.worker('옥절')
        self.frames = self.frames[2:]
        counter = itertools.count()
        with patch('swmanager.startup_login.time.monotonic', side_effect=lambda: next(counter)):
            run(w, self.cfg, lambda: True, Mock(), self.stop, transport=self.transport)
        self.assertEqual([a for _, a in w.history], ['startup_start', 'startup_mail_close'])

    def test_unknown_account_stops_on_the_select_screen(self):
        w = self.worker('희옥')
        with self.assertRaises(LaunchError):
            self.login(w)
        self.assertEqual([a for _, a in w.history], ['relogin_confirm'])   # 계정 줄은 누르지 않음


class Job(unittest.TestCase):
    def setUp(self):
        relogin.RUNNING.clear()
        self.results = []
        self.done = threading.Event()

    def callback(self, cid, status, detail):
        self.results.append((cid, status, detail))
        self.done.set()

    def manager(self, w):
        daily = SimpleNamespace(busy=set(), lock=threading.RLock(), stop=threading.Event(), launcher=None)
        m = SimpleNamespace(workers=[w], emergency=threading.Event(), cfg={'data_dir': '.'}, daily_startup=daily)
        m.resume_worker = Mock(side_effect=lambda worker: worker.paused.clear())
        return m

    def worker(self, wid, name, unresolved=()):
        flags = {}
        store = SimpleNamespace(unresolved=lambda account: list(unresolved),
                                flag=lambda account, key, *value: flags.get(key))
        paused = threading.Event()
        paused.set()
        return SimpleNamespace(id=wid, account={'summoner_name': name}, name=wid, store=store, paused=paused,
                               stop=threading.Event(), history=[], operation=None, boot_preparing=False)

    def test_success_resumes_and_releases_every_account(self):
        for wid, name in (('account1', '다에'), ('account2', '옥절'), ('account3', '희옥')):
            self.done.clear()
            w = self.worker(wid, name)
            m = self.manager(w)
            seen = {}

            def fake_login(worker, cfg, allowed, progress, stop, **kw):
                seen['holding'] = worker.boot_preparing and worker.id in m.daily_startup.busy
                seen['actions'] = kw['extra_actions']
                worker.history.append((0, 'relogin_confirm'))
                progress('game_wait', '')
            with patch('swmanager.startup_login.run', side_effect=fake_login):
                relogin.start(m, w, 'c-' + wid, self.callback).join(5)
            self.assertTrue(seen['holding'], wid)
            self.assertEqual(seen['actions'], relogin.ACTIONS)
            self.assertFalse(w.boot_preparing)
            self.assertNotIn(wid, m.daily_startup.busy)
            m.resume_worker.assert_called_once_with(w)
            cid, status, detail = self.results[-1]
            self.assertEqual((cid, status), ('c-' + wid, 'succeeded'))
            self.assertIn(name + ': 재로그인 완료 (로그인 만료 확인)', detail)

    def test_failure_reports_and_keeps_pause(self):
        w = self.worker('account2', '옥절')
        m = self.manager(w)
        with patch('swmanager.startup_login.run', side_effect=LaunchError('게임 접속 준비 제한시간 초과')):
            relogin.start(m, w, 'c1', self.callback).join(5)
        self.assertEqual(self.results[-1][1], 'failed')
        self.assertIn('제한시간 초과', self.results[-1][2])
        m.resume_worker.assert_not_called()
        self.assertFalse(w.boot_preparing)
        self.assertNotIn('account2', relogin.RUNNING)

    def test_guards_refuse_before_any_input(self):
        w = self.worker('account1', '다에', unresolved=[('x', 'purchase', 'uncertain')])
        m = self.manager(w)
        with patch('swmanager.startup_login.run') as login:
            with self.assertRaises(ValueError):
                relogin.start(m, w, 'c1', self.callback)
            w2 = self.worker('account3', '희옥')
            m2 = self.manager(w2)
            m2.daily_startup.busy.add('account3')
            with self.assertRaises(ValueError):
                relogin.start(m2, w2, 'c2', self.callback)
            m2.daily_startup.busy.clear()
            m2.emergency.set()
            with self.assertRaises(ValueError):
                relogin.start(m2, w2, 'c3', self.callback)
            login.assert_not_called()
        self.assertFalse(w.boot_preparing or w2.boot_preparing)


class Command(unittest.TestCase):
    def test_parse_for_all_accounts(self):
        for n in '123':
            for text in (n + '번 재로그인', n + '번 다시 로그인', n + '번 계정 로그인', n + '번 재로그인 후 관리 재개'):
                self.assertEqual(parse_command(text), ('account' + n, 'relogin'), text)
        self.assertEqual(parse_command('2번 던전 재시작'), ('account2', 'restart'))
        self.assertIn('재로그인', command_label('relogin'))

    def test_admitted_beside_pending_requests_but_not_an_uncertain_purchase(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        w = SimpleNamespace(id='account2', account={}, name='옥절')
        m = SimpleNamespace(workers=[w], emergency=threading.Event())
        commands = RemoteCommands(m, Path(temp.name) / 'remote.db')
        self.addCleanup(commands.db.close)
        commands.db.execute("INSERT INTO commands VALUES('d1','owner','account2','dungeon:death',9e12,'running','')")
        self.assertTrue(commands.queue_command('owner', 'account2', 'relogin')[1])
        self.assertFalse(commands.queue_command('owner', 'account2', 'relogin')[1])   # 같은 요청 중복 없음
        commands.db.execute("DELETE FROM commands")
        commands.db.execute("INSERT INTO commands VALUES('p1','owner','account2','purchase',0,'uncertain','')")
        with self.assertRaises(ValueError):
            commands.queue_command('owner', 'account2', 'relogin')

    def test_menu_has_relogin_button_for_every_account(self):
        from swmanager.channel_menu import account_branch, actions
        for n in '123':
            texts = [b['messageText'] for b in actions(account_branch(n, '관리'))]
            self.assertIn(n + '번 재로그인', texts)

    def test_relogin_button_is_visible_everywhere(self):
        # 2026-12-05 17:3x user: "카톡에 재로그인 버튼을 만들어놔야지"
        from swmanager.channel_menu import account_branch, account_menu, actions, home, relogin_menu
        from swmanager.channel_tools import handle
        for n in '123':
            # 관리 메뉴: 접힌 칩이 아니라 카드 버튼
            cards = account_branch(n, '관리')['template']['outputs']
            card_texts = [b['messageText'] for c in cards for b in c['textCard']['buttons']]
            self.assertIn(n + '번 재로그인', card_texts)
            self.assertLessEqual(len(cards), 3)
            # 계정 카드: 세 모드 모두 첫 칩
            for account in ({}, {'activity_mode': 'world_arena_only'}, {'observation_only': True}):
                w = SimpleNamespace(account=account, status=lambda n=n: {'id': 'account' + n, 'name': n + '번'})
                with patch('swmanager.channel_menu.readable_summary',
                                return_value={'name': n + '번', 'badge': '', 'seen': ''}), \
                        patch('swmanager.channel_menu.summary_lines', return_value=[]):
                    reply = account_menu(w)
                chips = reply['template']['quickReplies']
                self.assertEqual(chips[0]['messageText'], n + '번 재로그인', account)
                self.assertLessEqual(len(chips), 6)
        # 홈 → 재로그인 메뉴 → 계정 고르기 (메뉴는 실행하지 않음)
        workers = [SimpleNamespace(id='account' + n, account={'summoner_name': s}) for n, s in zip('123', ('다에', '옥절', '희옥'))]
        self.assertIn('재로그인 메뉴', [a['messageText'] for a in actions(home(workers))])
        menu = relogin_menu(workers)
        self.assertEqual([a['messageText'] for a in actions(menu)][:3], ['1번 재로그인', '2번 재로그인', '3번 재로그인'])
        self.assertIn('2번 옥절 재로그인', str(menu))
        for text in [a['messageText'] for a in actions(menu)]:
            if text != '홈':
                self.assertEqual(parse_command(text)[1], 'relogin')
        m = SimpleNamespace(workers=workers, emergency=threading.Event())
        opened = handle(SimpleNamespace(manager=m), 'owner', '재로그인 메뉴')
        self.assertIn('2번 재로그인', str(opened))


if __name__ == '__main__':
    unittest.main()
