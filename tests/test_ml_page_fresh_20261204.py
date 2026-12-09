"""관리자 '학습 · 승률' 탭 — 원본이 바뀌면 30초 안에 반영 · 바뀐 구역만 다시 그리기 (설계 12, 2026-12-04).

사용자 12-03 23:5x "지금 관리자에 뜨는 그래프들 최신 데이터 바로바로 반영하는 거야?" — 예전에는 5분마다 전체를 다시 만들어
(위젯 약 440개, 오프라인 3~5 s 멈춤) 늦고 버벅였다. 임시 폴더만 사용 — 실제 data-runtime은 읽지도 쓰지 않는다.
"""
import copy
import json
import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

from swmanager import ml_metrics
from test_ml_page_20261202 import make_runtime


class SignatureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.rt = make_runtime(self.base)

    def tearDown(self):
        self.tmp.cleanup()

    def sig(self):
        return ml_metrics.signature(root=self.base, runtime=self.rt)

    def bump(self, path, text):
        st = path.stat() if path.exists() else None
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write(text)
        if st:   # 같은 초 안에 써도 다르게 보이도록 수정 시각을 확실히 옮김
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))

    def test_changes_when_sources_change(self):
        a = self.sig()
        self.assertEqual(a, self.sig())
        self.bump(self.rt / 'ml' / 'history.jsonl', '\n')
        b = self.sig()
        self.assertNotEqual(a, b)
        self.bump(self.rt / 'world-arena.sqlite3', '')
        os.utime(self.rt / 'world-arena.sqlite3', ns=(0, time.time_ns() + 5 * 10 ** 9))
        self.assertNotEqual(b, self.sig())

    def test_collector_heartbeat_ignored_but_count_counts(self):
        p = self.rt / 'replay-study-account2.json'
        d = {'account': 'account2', 'state': 'recording', 'detail': '녹화 중', 'started': '2026-12-03 19:00:00',
             'updated': '2026-12-04 00:01:00', 'target': 1000, 'recorded': 10}
        p.write_text(json.dumps(d), encoding='utf-8')
        a = self.sig()
        d['updated'] = '2026-12-04 00:02:00'
        p.write_text(json.dumps(d), encoding='utf-8')
        self.assertEqual(a, self.sig(), "매 분 바뀌는 'updated'만으로는 다시 읽지 않음")
        d['recorded'] = 11
        p.write_text(json.dumps(d), encoding='utf-8')
        self.assertNotEqual(a, self.sig())

    def test_missing_files_do_not_fail(self):
        empty = self.base / 'empty'
        (empty / 'ml').mkdir(parents=True)
        s = ml_metrics.signature(root=empty, runtime=empty)
        self.assertTrue(all(x is None for x in s))


class PageFreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.rt = make_runtime(self.base)
        (self.rt / 'replay-study-account2.json').write_text(json.dumps(
            {'account': 'account2', 'state': 'recording', 'detail': '녹화 중', 'started': '2026-12-03 19:00:00',
             'updated': '2026-12-04 00:01:00', 'target': 1000, 'recorded': 10}), encoding='utf-8')
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest('no display: %s' % exc)
        self.root.geometry('1000x800')
        from swmanager.dashboard import Dashboard
        from swmanager.ml_page import MlPage

        class Ui:
            label = Dashboard.label
            button = Dashboard.button
            lighten = staticmethod(Dashboard.lighten)
        ui = Ui()
        ui.root = self.root
        ui.manager = type('M', (), {'cfg': {'data_dir': str(self.rt)}})()
        ui.account_name = lambda a: {'account1': '다에', 'account2': '옥절', 'account3': '희옥'}[a]
        frame = tk.Frame(self.root)
        frame.pack(fill='both', expand=True)
        self.page = MlPage(ui, frame)
        self.root.update()

    def tearDown(self):
        self.root.destroy()
        self.tmp.cleanup()

    def load(self):
        d = ml_metrics.load(root=self.base, runtime=self.rt)
        d['signature'] = ml_metrics.signature(root=self.base, runtime=self.rt)
        return d

    def test_same_data_keeps_widgets(self):
        p = self.page
        data = self.load()
        p.render(data)
        self.root.update()
        tiles = [str(w) for w in p.tiles.winfo_children()]
        plan = [str(w) for w in p.plan.winfo_children()]
        hero_key = p.hero_chart._key
        p.render(copy.deepcopy(data))
        self.root.update()
        self.assertEqual(tiles, [str(w) for w in p.tiles.winfo_children()])
        self.assertEqual(plan, [str(w) for w in p.plan.winfo_children()])
        self.assertEqual(hero_key, p.hero_chart._key)
        self.assertEqual(p.sig, data['signature'])
        # 옥절이 아닌 계정 경기는 타일을 건드리지 않음, 옥절 경기는 글자만 바꿈
        # (12-05 §3 11번: 모양이 같으면 같은 위젯을 제자리 갱신 — 예전에는 6개를 새로 만들었음)
        d = copy.deepcopy(data)
        d['recent']['account1'] = (99.0, 10.0, 30)
        p.render(d)
        self.assertEqual(tiles, [str(w) for w in p.tiles.winfo_children()])
        d = copy.deepcopy(d)
        rate, prev, n = d['recent']['account2']
        d['recent']['account2'] = ((rate or 50) + 1, prev, n)
        p.render(d)
        self.root.update()
        self.assertEqual(tiles, [str(w) for w in p.tiles.winfo_children()])
        self.assertEqual(p._tile_cells['tiles'][0]['value'].cget('text'), '%.1f%%' % ((rate or 50) + 1))
        self.assertEqual(len(p.tiles.winfo_children()), 6)

    def test_collector_updates_in_place(self):
        p = self.page
        data = self.load()
        p.render(data)
        self.root.update()
        cell = p._collect_cells['acc']['account2']
        before = [str(w) for w in p.collect.winfo_children()]
        d = copy.deepcopy(data)
        d['collectors']['account2'].update(recorded=11, state='stopped', label='정지', updated='2026-12-04 00:09:00')
        p.render(d)
        self.root.update()
        self.assertEqual(before, [str(w) for w in p.collect.winfo_children()])
        self.assertIs(cell, p._collect_cells['acc']['account2'])
        self.assertEqual(cell['line'].cget('text'), '이번 수집 11판 / 목표 1000 · 00:09 갱신')
        self.assertEqual(cell['chip'].cget('text'), '● 정지')
        self.assertEqual(cell['chip'].cget('fg'), p.COLLECT_COLOR['stopped'])
        self.assertAlmostEqual(cell['bar'].frac, 11 / 1000)
        # 모양이 바뀌면(목표 없음 → 막대 없음) 새로 만듦
        d = copy.deepcopy(d)
        d['collectors']['account2']['target'] = None
        p.render(d)
        self.root.update()
        self.assertNotEqual(before, [str(w) for w in p.collect.winfo_children()])
        self.assertIsNone(p._collect_cells['acc']['account2']['bar'])

    def test_clear_destroys_in_one_call_and_frees_commands(self):
        from swmanager.ml_page import clear
        host = tk.Frame(self.root)
        host.pack()
        inner = tk.Frame(host)
        inner.pack()
        b = tk.Button(inner, text='x', command=lambda: None)
        b.pack()
        lab = tk.Label(host, text='y')
        lab.pack()
        lab.bind('<Configure>', lambda e: None)
        cmds = list(b._tclCommands or []) + list(lab._tclCommands or [])
        self.assertTrue(cmds)
        paths = [str(inner), str(b), str(lab)]
        clear(host)
        self.assertEqual(host.winfo_children(), [])
        self.assertEqual(host.children, {})
        for path in paths:
            self.assertFalse(self.root.tk.getboolean(self.root.tk.call('winfo', 'exists', path)))
        for name in cmds:   # 콜백 Tcl 명령도 tkinter destroy()처럼 지워짐
            self.assertEqual(self.root.tk.call('info', 'commands', name), '')
        clear(host)   # 빈 컨테이너도 문제없음

    def test_check_reads_only_when_changed_visible_and_quiet(self):
        p = self.page
        calls = []
        p.refresh = lambda: calls.append(1)
        p.runtime = self.rt
        orig = ml_metrics.signature
        ml_metrics.signature = lambda root=None, runtime=None: orig(root=self.base, runtime=runtime)
        try:
            p.render(self.load())
            self.root.update()
            self.assertFalse(p.check())                    # 바뀐 것 없음
            self.bump_history()
            self.root.tk.call('set', '::swScrollAt', self.root.tk.call('clock', 'milliseconds'))
            self.assertFalse(p.check())                    # 스크롤 중 → 다음 확인으로
            self.root.tk.call('set', '::swScrollAt', 0)
            self.assertTrue(p.check())                     # 바뀜 → 다시 읽기
            p.render(self.load())
            self.assertFalse(p.check())
            p.loaded_at -= 301                             # 5분 안전망
            self.assertTrue(p.check())
            p.page.pack_forget()
            self.root.update()
            p.loaded_at -= 301
            self.assertFalse(p.check())                    # 안 보이면 읽지 않음
        finally:
            ml_metrics.signature = orig
        self.assertEqual(len(calls), 2)

    def bump_history(self):
        path = self.rt / 'ml' / 'history.jsonl'
        st = path.stat()
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write('\n')
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))


if __name__ == '__main__':
    unittest.main()
