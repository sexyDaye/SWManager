"""관리자 스크롤 버벅임 개선 (설계 12 '2026-12-03 스크롤 버벅임 개선').

오프라인 창(가짜 계정, 게임 연결 없음, 데이터 폴더는 임시 폴더)으로 확인:
- 휠·스크롤 영역·스크롤바가 Tcl에서만 처리됨(파이썬 콜백 없음) · 작은 휠 값(정밀 터치패드)도 쌓여서 움직임
- 보이는 화면만 움직임
- 차트 마우스 오버: 조용할 때만 툴팁, 스크롤 직후엔 안 그리고 지움, 떠나면 지움
- 버튼 밝아짐이 Tcl에서 동작(색 바꾸기·비활성 포함)
- 계정 카드는 개요가 보일 때만 갱신, 개요로 돌아오면 바로 그림
- 일시정지 버튼은 상태가 바뀔 때만 다시 설정(Tcl 명령이 0.75 s마다 쌓이지 않음), 동작은 그대로
"""
import collections
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager import ui_scroll
from swmanager.dashboard import Dashboard


def find_scroll(page):
    stack = [page]
    while stack:
        w = stack.pop()
        if isinstance(w, tk.Canvas) and any(w.type(i) == 'window' for i in w.find_all()):
            return w
        stack.extend(w.winfo_children())


class ManagerScroll(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        now = time.time()
        cls.statuses = []
        workers = []
        for i, name in enumerate(('다에', '옥절', '희옥')):
            s = dict(id='account%d' % (i + 1), name='%d번 계정' % (i + 1), summoner_name=name, state='running', paused=False,
                     last_seen=now, progress={}, restarts=0, last_action='open_repeat', reason='', user_wait=False,
                     energy=100 + i, energy_updated=now)
            cls.statuses.append(s)
            workers.append(SimpleNamespace(
                id=s['id'], name=s['name'], account={'id': s['id'], 'summoner_name': name}, cfg={'data_dir': cls.tmp.name},
                status=lambda s=s: s, last_image=Image.new('RGB', (1280, 720), '#334'),
                history=collections.deque([(now, 'start_battle')]), start_remote=lambda *a, **k: None, world_cycle=None,
                challenge=SimpleNamespace(summary=lambda: {}), store=SimpleNamespace(flag=lambda *a: False)))
        cls.calls = []
        mgr = SimpleNamespace(
            workers=workers, cfg={'mode': 'windows', 'accounts': [w.account for w in workers], 'data_dir': cls.tmp.name},
            report_interval=15, next_report=time.monotonic() + 900, notifier=SimpleNamespace(last_delivery=''),
            daily_startup=SimpleNamespace(settings={'enabled': True}, summary=lambda: '', set_enabled=lambda v: None, request=lambda: ''),
            connector=None, image_bridge=None, skill_server=SimpleNamespace(last_request=None, commands=None),
            start=lambda: None, close=lambda: None, emergency_stop=lambda: None, resume_worker=lambda w: None,
            save_report_interval=lambda n: None, send_report=lambda **k: None)
        try:
            cls.ui = Dashboard(mgr)
        except tk.TclError as exc:
            raise unittest.SkipTest('no display: %s' % exc)
        cls.ui.root.geometry('1000x700+40+40')
        cls.ui.update()
        cls.settle()

    @classmethod
    def tearDownClass(cls):
        cls.ui.root.destroy()
        cls.tmp.cleanup()

    @classmethod
    def settle(cls, n=10):
        for _ in range(n):
            cls.ui.root.update()

    def tall_ml_page(self):
        """학습 탭 본문을 화면보다 길게(데이터 없이도 스크롤 확인 가능하게)"""
        page = self.ui.ml_page
        if not getattr(self, '_filled', False):
            for _ in range(40):
                tk.Label(page.recog, text='채움', height=2).pack()
            ManagerScroll._filled = True
        self.ui.show_page('ml')
        self.settle()
        return page.scroll

    def wheel(self, canvas, delta, n=1):
        for _ in range(n):
            canvas.event_generate('<MouseWheel>', delta=delta, x=50, y=50)
        self.settle()

    # ------------------------------------------------------------------ 휠·스크롤바
    def test_scroll_path_has_no_python_callbacks(self):
        t = self.ui.root.tk
        script = t.call('bind', 'all', '<MouseWheel>')
        self.assertIn('::swScrollWheel', script)
        self.assertEqual(script.count('::swScrollWheel'), 2)            # 개요 + 학습 탭
        for key in ('overview', 'ml'):
            c = find_scroll(self.ui.pages[key])
            body = c.itemcget([i for i in c.find_all() if c.type(i) == 'window'][0], 'window')
            self.assertEqual(t.call('bind', body, '<Configure>').strip(), '%s configure -scrollregion [%s bbox all]' % (c, c))
            self.assertTrue(str(c.cget('yscrollcommand')).endswith(' set'))
            bar = next(w for w in c.master.winfo_children() if w is not c)
            self.assertEqual(str(bar.cget('command')), '%s yview' % c)

    def test_small_wheel_values_accumulate(self):
        c = self.tall_ml_page()
        c.yview_moveto(0)
        self.settle()
        self.wheel(c, -30, 1)                       # 한 번은 보폭(보이는 높이의 1/10)의 1/4 → 몇 px
        first = c.yview()[0]
        self.wheel(c, -30, 7)
        self.assertGreater(first, 0.0)              # 예전엔 int(-30/120) = 0이라 전혀 안 움직임
        self.assertGreater(c.yview()[0], first)
        bar = next(w for w in c.master.winfo_children() if w is not c)
        self.assertAlmostEqual(float(bar.get()[0]), c.yview()[0], places=3)   # 스크롤바도 따라옴
        top = c.yview()[0]
        self.wheel(c, 120, 1)                       # 위로
        self.assertLess(c.yview()[0], top)

    def test_only_visible_page_scrolls(self):
        ml = self.tall_ml_page()
        ml.yview_moveto(0)
        self.ui.show_page('history')
        self.settle()
        self.wheel(ml, -120, 3)
        self.assertEqual(ml.yview()[0], 0.0)

    # ------------------------------------------------------------------ 차트 마우스 오버
    def test_chart_hover_only_when_not_scrolling(self):
        self.tall_ml_page()
        chart = self.ui.ml_page.win_chart
        chart.set_data(['a', 'b', 'c'], [{'name': 'x', 'color': '#338ced', 'values': [40, 50, 60]}])
        self.ui.root.tk.call('set', '::swScrollAt', 0)
        self.settle()
        chart.event_generate('<Motion>', x=chart.winfo_width() // 2, y=80)
        self.settle()
        self.assertTrue(chart.find_withtag('hover'))
        self.wheel(self.ui.ml_page.scroll, -120, 1)        # 스크롤하면 툴팁 지움
        self.assertFalse(chart.find_withtag('hover'))
        chart.event_generate('<Motion>', x=chart.winfo_width() // 2, y=80)   # 스크롤 직후(0.3 s 안)엔 안 그림
        self.settle()
        self.assertFalse(chart.find_withtag('hover'))
        self.ui.root.tk.call('set', '::swScrollAt', 0)
        chart.event_generate('<Motion>', x=chart.winfo_width() // 2, y=80)
        self.settle()
        self.assertTrue(chart.find_withtag('hover'))
        chart.event_generate('<Leave>')
        self.settle()
        self.assertFalse(chart.find_withtag('hover'))

    # ------------------------------------------------------------------ 버튼 밝아짐
    def test_button_hover_in_tcl(self):
        frame = tk.Frame(self.ui.root)
        b = self.ui.button(frame, '시험', lambda: None, '#202c3e')
        frame.place(x=0, y=0)            # 화면에 있어야 Enter가 옴(Tk 규칙, 예전 파이썬 바인딩도 같음)
        b.pack()
        self.settle()
        b.event_generate('<Enter>')
        self.assertEqual(b.cget('bg'), Dashboard.lighten('#202c3e', 0.12))
        b.event_generate('<Leave>')
        self.assertEqual(b.cget('bg'), '#202c3e')
        self.ui.paint(b, '#3d66d1', '#ffffff')
        b.event_generate('<Enter>')
        self.assertEqual(b.cget('bg'), Dashboard.lighten('#3d66d1', 0.12))
        b.event_generate('<Leave>')
        self.assertEqual(b.cget('bg'), '#3d66d1')
        b.configure(state='disabled')
        b.event_generate('<Enter>')
        self.assertEqual(b.cget('bg'), '#3d66d1')
        path = str(b)
        frame.destroy()
        self.assertFalse(int(self.ui.root.tk.call('info', 'exists', '::swBtnBase(%s)' % path)))

    # ------------------------------------------------------------------ 계정 카드
    def test_cards_refresh_only_on_overview(self):
        row = self.ui.rows[0]
        self.ui.show_page('overview')
        self.settle()
        self.ui.update()
        before = row['count'].cget('text')
        self.ui.show_page('history')
        self.settle()
        self.statuses[0]['paused'] = True
        self.statuses[0]['reason'] = 'windows_emergency_stop'
        try:
            self.ui.update()
            self.assertEqual(row['count'].cget('text'), before)        # 숨김 중엔 그대로
            self.assertEqual(row['toggle'].cget('text'), '일시정지')
            self.ui.show_page('overview')
            self.settle()                                                # 돌아오면 바로(after_idle) 그림
            self.assertEqual(row['toggle'].cget('text'), '관리 재개')
        finally:
            self.statuses[0]['paused'] = False
            self.statuses[0]['reason'] = ''
            self.ui.update()

    def test_toggle_reconfigured_only_on_change(self):
        self.ui.show_page('overview')
        self.settle()
        row, s = self.ui.rows[1], self.statuses[1]
        self.ui.update()
        n = len(getattr(row['toggle'], '_tclCommands', None) or [])
        for _ in range(5):
            self.ui.update()
        self.assertEqual(len(getattr(row['toggle'], '_tclCommands', None) or []), n)   # 예전엔 0.75 s마다 +1
        hit = []
        old = (self.ui.resume, self.ui.pause_worker, self.ui.start_world_arena_batch)
        self.ui.resume = lambda w: hit.append(('resume', w.id))
        self.ui.pause_worker = lambda w: hit.append(('pause', w.id))
        self.ui.start_world_arena_batch = lambda w: hit.append(('wa_batch', w.id))
        try:
            row['toggle_sig'] = None
            self.ui.update(); row['toggle'].invoke()
            s['paused'] = True
            self.ui.update(); self.assertEqual(row['toggle'].cget('text'), '관리 재개'); row['toggle'].invoke()
            s['paused'] = False
            s['state'] = 'world_arena_home'
            s['world_arena'] = {'enabled': False}
            self.ui.update(); self.assertEqual(row['toggle'].cget('text'), '월드아레나 총 30판'); row['toggle'].invoke()
            self.assertEqual(hit, [('pause', 'account2'), ('resume', 'account2'), ('wa_batch', 'account2')])
            self.ui.manager.workers[1].account['observation_only'] = True
            self.ui.update()
            self.assertEqual((row['toggle'].cget('text'), str(row['toggle'].cget('state'))), ('관찰 전용', 'disabled'))
        finally:
            self.ui.resume, self.ui.pause_worker, self.ui.start_world_arena_batch = old
            self.ui.manager.workers[1].account.pop('observation_only', None)
            s.update(paused=False, state='running')
            s.pop('world_arena', None)
            self.ui.update()


class TclOnly(unittest.TestCase):
    def test_install_is_idempotent_and_quiet_check(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest('no display: %s' % exc)
        try:
            root.withdraw()
            ui_scroll._install(root)
            ui_scroll._install(root)
            root.tk.call('set', '::swScrollAt', 0)
            self.assertEqual(int(root.tk.call('::swScrollQuiet')), 1)
            root.tk.call('set', '::swScrollAt', root.tk.call('clock', 'milliseconds'))
            self.assertEqual(int(root.tk.call('::swScrollQuiet')), 0)
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
