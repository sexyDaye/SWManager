"""관리자 '학습 · 승률' 탭 (설계 34 §7.10, 사용자 2026-12-02 22:30
"머신러닝 개선 수치를 관리자에서 그래프로 눈에 잘 들어오게").

읽기 전용 화면. 수치는 swmanager/ml_metrics.py가 모은다. 그래프는 tk Canvas로 직접 그린다(추가 패키지 없음).
색: 범주 색은 고정 순서(파랑·주황·청록·노랑, 어두운 카드 #151e2b에서 색각 검사 통과), 회색 점선 = 비교 규칙,
노란 점선 = 목표. 상태 색(달성·근접·미달)은 항상 글자와 함께 쓴다.
"""
import math
import os
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace

from . import ml_metrics, ui_scroll
from .dashboard import BG, CARD, TEXT, MUTED, LINE, SURFACE, PRIMARY, CHIP_BG, FONT

SERIES = ('#338ced', '#e76624', '#00a888', '#d28e05')     # 범주 1~4 (고정 순서)
RULE = '#7f8ea6'                                            # 비교 규칙(회색)
TARGET = '#f2c46d'                                          # 목표선
GRID = '#1e2938'
GOOD, WARN, BAD = '#0aac23', '#fbb315', '#dc3c3d'          # 상태 색(글자와 함께)
ACCOUNT_COLOR = {'account2': SERIES[0], 'account1': SERIES[1], 'account3': SERIES[2]}
REFRESH_MS = 5 * 60 * 1000
# 2026-12-04 (설계 12): 보이는 동안 30초마다 원본 서명만 비교 → 바뀌었을 때만 다시 읽음(5분 주기 다시 읽기는 안전망)
CHECK_MS = 30 * 1000


def nice_step(raw):
    if raw <= 0:
        return 1
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def clear(container):
    """2026-12-04 (설계 12): 자식 위젯을 Tcl destroy 한 번으로 지움. tkinter destroy()는 맨 아래 위젯부터 하나씩 Tcl destroy를
    불러 위젯 142개에 0.29 s(한 번에 0.026 s). 파이썬 쪽 정리(콜백 Tcl 명령 삭제·children 표)는 tkinter와 같게."""
    kids = list(container.children.values())
    if not kids:
        return
    container.tk.call('destroy', *[w._w for w in kids])

    def forget(w):
        for c in list(w.children.values()):
            forget(c)
        w.children.clear()
        tk.Misc.destroy(w)
    for w in kids:
        forget(w)
        container.children.pop(w._name, None)


class LineChart(tk.Canvas):
    """Line chart with a legend row, recessive grid, reference lines, change markers, direct end labels and a
    hover crosshair + tooltip. Values may be None (gap)."""

    def __init__(self, parent, height=200, unit='%', decimals=1, pad_right=96, signed=False):
        super().__init__(parent, height=height, bg=CARD, highlightthickness=0)
        self.unit, self.decimals, self.pad_r, self.signed = unit, decimals, pad_right, signed
        self.pad_l, self.pad_t, self.pad_b = 42, 30, 24
        self.xs, self.xs_full, self.series, self.refs, self.markers, self.xnum = [], [], [], [], [], None
        self.y_range, self.empty = None, '데이터 없음'
        self.xnum_lo, self.xnum_hi = 0.0, 1.0
        self.font = tkfont.Font(family=FONT, size=8)
        self._key = None
        self.tip_font = tkfont.Font(family=FONT, size=9)
        self.bind('<Configure>', lambda e: self.redraw())
        # 2026-12-03 스크롤 버벅임(설계 12): 마우스 오버는 Tcl에서 스크롤 중이면 거르고, 떠나면 Tcl에서 지움(파이썬 콜백 없음)
        ui_scroll.hover_chart(self, lambda x, y: self.hover(SimpleNamespace(x=x, y=y)))

    # ---------------------------------------------------------------- data
    def set_data(self, xs, series, refs=(), markers=(), xs_full=None, y_range=None, empty='데이터 없음', xnum=None):
        """series: [{name, color, values, width=2, dash=None, legend=True, end=True}]
        refs: [{y, text, color, dash}]   markers: [{index, text, detail: [str]}]"""
        # 2026-12-04 (설계 12): 같은 데이터면 다시 그리지 않음(크기 바뀜은 <Configure>가 그림)
        key = repr((list(xs), series, refs, markers, xs_full, y_range, empty, xnum))
        if key == self._key:
            return
        self._key = key
        self.xs = list(xs)
        self.xs_full = list(xs_full or xs)
        self.series = [dict(s) for s in series]
        self.refs = [dict(r) for r in refs]
        self.markers = [dict(m) for m in markers]
        self.y_range, self.empty = y_range, empty
        # xnum: numeric x per point (e.g. watched battles) -> proportional spacing and numeric ticks
        self.xnum = list(xnum) if xnum and len(xnum) == len(self.xs) else None
        self.redraw()

    def fmt(self, v):
        return (('{:+,.%df}' if self.signed else '{:,.%df}') % self.decimals).format(v) + self.unit

    # ---------------------------------------------------------------- geometry
    def _bounds(self):
        w, h = max(1, self.winfo_width()), max(1, self.winfo_height())
        return self.pad_l, self.pad_t, w - self.pad_r, h - self.pad_b

    def _x(self, i):
        left, _, right, _ = self._bounds()
        n = len(self.xs)
        if self.xnum:
            return self._xv(self.xnum[i])
        return (left + right) / 2 if n <= 1 else left + (right - left) * i / (n - 1)

    def _xv(self, v):
        left, _, right, _ = self._bounds()
        return left + (right - left) * (v - self.xnum_lo) / ((self.xnum_hi - self.xnum_lo) or 1)

    def _y(self, v):
        _, top, _, bottom = self._bounds()
        lo, hi = self.lo, self.hi
        return bottom - (bottom - top) * (v - lo) / ((hi - lo) or 1)

    def _range(self):
        vals = [v for s in self.series for v in s['values'] if v is not None]
        vals += [r['y'] for r in self.refs if r.get('fit', True)]
        if self.y_range:
            lo, hi = self.y_range
        elif vals:
            lo, hi = min(vals), max(vals)
        else:
            lo, hi = 0, 1
        if hi - lo < 1e-9:
            lo, hi = lo - 1, hi + 1
        span = hi - lo
        step = nice_step(span / 4)
        if not self.y_range:
            lo = math.floor((lo - span * .06) / step) * step
            hi = math.ceil((hi + span * .06) / step) * step
        self.lo, self.hi, self.step = lo, hi, step

    # ---------------------------------------------------------------- draw
    def redraw(self):
        self.delete('all')
        self.pad_t = 30 + 15 * (self._legend(self.pad_l, draw=False) - 1)
        left, top, right, bottom = self._bounds()
        if right - left < 40 or bottom - top < 30:
            return
        has_data = any(v is not None for s in self.series for v in s['values'])
        if not self.xs or not has_data:
            self.create_text((left + right) / 2, (top + bottom) / 2, text=self.empty, fill=MUTED, font=self.tip_font)
            return
        self._range()
        if self.xnum:
            lo, hi = min(self.xnum), max(self.xnum)
            step = nice_step(max(1, hi - lo) / 5)
            self.xnum_lo, self.xnum_hi = math.floor(lo / step) * step, math.ceil(hi / step) * step
            if self.xnum_hi <= self.xnum_lo:
                self.xnum_hi = self.xnum_lo + step
        self._legend(left)
        # grid + y labels (recessive)
        v = self.lo
        while v <= self.hi + 1e-9:
            y = self._y(v)
            self.create_line(left, y, right, y, fill=GRID)
            tick = ('{:,.0f}' if self.step >= 1 else '{:,.1f}').format(v)
            if self.signed and v > 1e-9:
                tick = '+' + tick
            self.create_text(left - 6, y, text=tick + self.unit,
                             anchor='e', fill=MUTED, font=self.font)
            v += self.step
        # x labels: at most ~7, always the last (numeric x: round ticks)
        n = len(self.xs)
        if self.xnum:
            step = nice_step(max(1, self.xnum_hi - self.xnum_lo) / 5)
            v = self.xnum_lo
            while v <= self.xnum_hi + 1e-9:
                self.create_text(self._xv(v), bottom + 12, text='{:,.0f}'.format(v), fill=MUTED, font=self.font)
                v += step
        every = max(1, math.ceil(n / 7))
        shown = [] if self.xnum else list(range(0, n, every))
        if shown and shown[-1] != n - 1:
            if n - 1 - shown[-1] < max(1, every * .6):
                shown[-1] = n - 1       # 마지막 라벨과 겹치면 바로 앞 라벨을 마지막으로 대체
            else:
                shown.append(n - 1)
        for i in shown:
            self.create_text(self._x(i), bottom + 12, text=self.xs[i], fill=MUTED, font=self.font)
        # change markers: one dashed line per day; labels that would overlap are merged into one count
        groups = []
        for m in sorted((m for m in self.markers if 0 <= m['index'] < n), key=lambda m: m['index']):
            x = self._x(m['index'])
            self.create_line(x, top - 4, x, bottom, fill='#3a4a63', dash=(2, 3))
            k = len(m.get('detail', [])) or 1
            if groups and x - groups[-1][0] < 46:
                groups[-1][1] += k
            else:
                groups.append([x, k])
        for x, k in groups:
            self.create_text(min(x, right - 18), top - 8, text='변경 %d' % k, fill=MUTED, font=self.font)
        # reference lines (target / 50%)
        ends = []
        for r in self.refs:
            if not (self.lo <= r['y'] <= self.hi):
                continue
            y = self._y(r['y'])
            self.create_line(left, y, right, y, fill=r.get('color', TARGET), dash=r.get('dash', (5, 4)))
            if r.get('text'):
                ends.append([y, r['text'], MUTED, None])
        # series
        for s in self.series:
            pts = [(self._x(i), self._y(v)) for i, v in enumerate(s['values']) if v is not None]
            seg = []
            for i, v in enumerate(s['values'] + [None]):
                if v is None:
                    if len(seg) >= 2:
                        self.create_line(*[c for p in seg for c in p], fill=s['color'], width=s.get('width', 2),
                                         dash=s.get('dash'), capstyle='round', joinstyle='round')
                    elif len(seg) == 1:   # 앞뒤가 빈 값인 외딴 점도 보이게
                        x0, y0 = seg[0]
                        self.create_oval(x0 - 3, y0 - 3, x0 + 3, y0 + 3, fill=s['color'], outline=CARD, width=1)
                    seg = []
                else:
                    seg.append((self._x(i), self._y(v)))
            if not s.get('dash') and len(pts) <= 16:
                for x, y in pts:
                    self.create_oval(x - 2.5, y - 2.5, x + 2.5, y + 2.5, fill=s['color'], outline=CARD, width=1)
            if pts:
                x, y = pts[-1]
                self.create_oval(x - 4, y - 4, x + 4, y + 4, fill=s['color'], outline=CARD, width=2)
                if s.get('end', True):
                    last = [v for v in s['values'] if v is not None][-1]
                    ends.append([y, '%s %s' % (s['name'], self.fmt(last)) + s.get('suffix', ''), TEXT, s['color']])
        # direct end labels, pushed apart vertically
        ends.sort(key=lambda e: e[0])
        for k in range(1, len(ends)):
            if ends[k][0] - ends[k - 1][0] < 13:
                ends[k][0] = ends[k - 1][0] + 13
        overflow = (ends[-1][0] - bottom - 4) if ends else 0
        if overflow > 0:
            for e in ends:
                e[0] -= overflow
        for y, text, color, mark in ends:
            x = right + 8
            if mark:
                self.create_line(x, y, x + 8, y, fill=mark, width=3, capstyle='round')
                x += 12
            self.create_text(x, y, text=text, anchor='w', fill=color, font=self.font)

    def _legend(self, left, draw=True):
        """Legend row(s) above the plot; wraps when it would pass the right edge. Returns the row count."""
        x, y, rows = left, 10, 1
        items = [(s['name'], s['color'], s.get('dash'), s.get('width', 2)) for s in self.series if s.get('legend', True)]
        items += [(r['legend'], r.get('color', TARGET), r.get('dash', (5, 4)), 1) for r in self.refs if r.get('legend')]
        if len(items) < 2 and not any(r.get('legend') for r in self.refs):
            return 1
        limit = max(1, self.winfo_width()) - 6
        for name, color, dash, width in items:
            need = 21 + self.font.measure(name)
            if x > left and x + need > limit:
                x, y, rows = left, y + 15, rows + 1
            if draw:
                self.create_line(x, y, x + 16, y, fill=color, width=max(2, width), dash=dash)
                self.create_text(x + 21, y, text=name, anchor='w', fill=MUTED, font=self.font)
            x += need + 14
        return rows

    # ---------------------------------------------------------------- hover
    def hover(self, e):
        self.delete('hover')
        if not self.xs or not any(v is not None for s in self.series for v in s['values']):
            return
        left, top, right, bottom = self._bounds()
        if e.x < left - 10 or e.x > right + 10:
            return
        n = len(self.xs)
        if self.xnum:
            i = min(range(n), key=lambda k: abs(self._x(k) - e.x))
        else:
            i = 0 if n <= 1 else max(0, min(n - 1, round((e.x - left) / ((right - left) / (n - 1)))))
        x = self._x(i)
        self.create_line(x, top, x, bottom, fill='#4a5d7a', tags='hover')
        rows = []
        for s in self.series:
            v = s['values'][i] if i < len(s['values']) else None
            if v is None:
                continue
            y = self._y(v)
            self.create_oval(x - 5, y - 5, x + 5, y + 5, fill=s['color'], outline=CARD, width=2, tags='hover')
            rows.append((s['color'], s['name'], self.fmt(v) + s.get('tip', [''] * n)[i] if s.get('tip') else self.fmt(v)))
        for m in self.markers:
            if m['index'] == i:
                for d in m.get('detail', []):
                    rows.append((None, '변경', d))
        title = self.xs_full[i] if i < len(self.xs_full) else self.xs[i]
        lh = 17
        w = max([self.tip_font.measure(title)] + [self.tip_font.measure('%s  %s' % (a, b)) + 16 for _, a, b in rows]) + 20
        h = lh * (len(rows) + 1) + 10
        tx = x + 12 if x + 12 + w < self.winfo_width() - 2 else x - 12 - w
        tx = max(2, min(tx, self.winfo_width() - w - 2))   # 좁은 카드에서도 잘리지 않게
        ty = max(2, min(e.y - h / 2, self.winfo_height() - h - 2))
        self.create_rectangle(tx, ty, tx + w, ty + h, fill='#0b111a', outline=LINE, tags='hover')
        self.create_text(tx + 10, ty + 5 + lh / 2, text=title, anchor='w', fill=TEXT,
                         font=(FONT, 9, 'bold'), tags='hover')
        for k, (color, name, value) in enumerate(rows, 1):
            yy = ty + 5 + lh * k + lh / 2
            px = tx + 10
            if color:
                self.create_line(px, yy, px + 8, yy, fill=color, width=3, tags='hover')
            self.create_text(px + 14, yy, text=name, anchor='w', fill=MUTED, font=self.tip_font, tags='hover')
            self.create_text(tx + w - 10, yy, text=value, anchor='e', fill=TEXT, font=self.tip_font, tags='hover')


class Bar(tk.Canvas):
    """Thin progress bar toward a target (tick at the target)."""

    def __init__(self, parent):
        super().__init__(parent, height=8, bg=CARD, highlightthickness=0)
        self.frac, self.color = None, SERIES[0]
        self.bind('<Configure>', lambda e: self.redraw())

    def set(self, frac, color):
        self.frac, self.color = frac, color
        self.redraw()

    def redraw(self):
        self.delete('all')
        if self.frac is None:
            return
        w = max(1, self.winfo_width())
        self.create_rectangle(0, 1, w, 7, fill=LINE, outline='')
        if self.frac > 0:
            self.create_rectangle(0, 1, max(4, w * min(1, self.frac)), 7, fill=self.color, outline='')


def status_of(value, target, near=5.0):
    if value is None or target is None:
        return '—', MUTED
    if value >= target:
        return '● 달성', GOOD
    if value >= target - near:
        return '● 근접', WARN
    return '● 미달', BAD


def delta_text(cur, prev, unit='%p'):
    if cur is None or prev is None:
        return '', MUTED
    d = cur - prev
    if abs(d) < 0.05:
        return '→ 지난 회차와 같음', MUTED
    return ('▲ +%.1f%s' % (d, unit), GOOD) if d > 0 else ('▼ %.1f%s' % (d, unit), BAD)


def day_label(day):
    return day[5:].replace('-', '.') if len(day) >= 10 else day


class MlPage:
    def __init__(self, ui, page):
        self.ui, self.page, self.data, self.loading = ui, page, None, False
        self.sig, self.loaded_at, self._last = None, 0.0, {}
        cfg = getattr(ui.manager, 'cfg', {}) or {}
        runtime = Path(cfg.get('data_dir') or (ml_metrics.ROOT / 'data-runtime'))
        if not (runtime / 'ml').exists():
            runtime = ml_metrics.ROOT / 'data-runtime'
        self.runtime = runtime
        header = tk.Frame(page, bg=BG)
        header.pack(fill='x', padx=26, pady=(24, 4))
        ui.label(header, '학습 · 승률', 20, bold=True).pack(side='left')
        ui.button(header, '학습 보고서', self.open_report).pack(side='right')
        ui.button(header, '새로고침', self.refresh, PRIMARY, '#ffffff').pack(side='right', padx=(0, 8))
        self.note = ui.label(page, '불러오는 중…', 10, MUTED)
        self.note.pack(anchor='w', padx=28, pady=(0, 10))
        host = tk.Frame(page, bg=BG)
        host.pack(fill='both', expand=True)
        canvas = tk.Canvas(host, bg=BG, highlightthickness=0)
        bar = ttk.Scrollbar(host, orient='vertical')
        bar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        body = tk.Frame(canvas, bg=BG)
        item = canvas.create_window((0, 0), window=body, anchor='nw')
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(item, width=e.width))
        self.scroll = canvas
        # 2026-12-03 스크롤 버벅임(설계 12): 휠·스크롤 영역·스크롤바를 Tcl에서만(작은 휠 값도 쌓아서 이동)
        ui_scroll.attach(ui.root, canvas, page, body, bar)
        # 0) 가장 중요한 지표(사용자 12-02 22:45): 관전할수록 정확도가 오르나 — 고정 시험지
        hero = tk.Frame(body, bg=CARD, padx=16, pady=12, highlightthickness=1, highlightbackground='#2f4a75')
        hero.pack(fill='x', padx=(26, 14), pady=(0, 12))
        top = tk.Frame(hero, bg=CARD)
        top.pack(fill='x')
        ui.label(top, '관전할수록 정확도가 오르나?', 13, TEXT, True).pack(side='left')
        ui.label(top, '가장 중요한 지표', 8, '#9fc0ff', True).pack(side='left', padx=(10, 0))
        self.hero_sub = ui.label(hero, '', 9, MUTED)
        self.hero_sub.configure(justify='left', wraplength=860)
        self.hero_sub.pack(anchor='w', pady=(2, 6))
        hero.bind('<Configure>', lambda e: self.hero_sub.configure(wraplength=max(300, e.width - 34)), add='+')
        self.hero_chips = tk.Frame(hero, bg=CARD)
        self.hero_chips.pack(fill='x', pady=(0, 6))
        self.hero_chart = LineChart(hero, height=250, unit='%p', signed=True, pad_right=200)
        self.hero_chart.pack(fill='x')
        # 1) 핵심 지표 타일 3 × 2
        self.tiles = tk.Frame(body, bg=BG)
        self.tiles.pack(fill='x', padx=(26, 14), pady=(0, 4))
        for c in range(3):
            self.tiles.grid_columnconfigure(c, weight=1, uniform='tile')
        self.legend_hint = ui.label(body, '읽는 법 — 파랑 = 학습 모델 · 회색 점선 = 비교 규칙(학습 없이 단순 규칙) · 노란 점선 = 목표. '
                                    '파랑이 회색보다 위에 있어야 학습이 의미 있고, 노란 선에 닿으면 목표 달성입니다.', 9, MUTED)
        self.legend_hint.configure(justify='left', wraplength=860)
        self.legend_hint.pack(anchor='w', padx=28, pady=(6, 10))
        # 본문 <Configure>는 스크롤 칸마다 옴(위치 변경) → 폭에만 맞추는 줄바꿈은 캔버스 크기가 바뀔 때만(본문 폭 = 캔버스 폭)
        self.scroll.bind('<Configure>', lambda e: self.legend_hint.configure(wraplength=max(300, e.width - 70)), add='+')
        # 2) 실전 승률 · 승점
        row = self.row(body)
        self.win_chart = self.chart(row, 0, '실전 월드아레나 승률 · 일별',
                                    '세 계정 하루 승률. 점선 = 50%(실력 매칭이라 제자리). 세로 점선 = 엔진 변경일(마우스를 올리면 내용)')
        self.rating_chart = self.chart(row, 1, '월드아레나 승점 · 일별 마지막 값',
                                       '옥절 목표 1200(심판자3). 승률보다 덜 흔들려서 추세를 보기 좋음', unit='', decimals=0)
        # 3) 학습 지표 4종 (모델 vs 규칙 vs 목표)
        self.section(body, '학습 지표 추이 — 모델 vs 규칙 vs 목표', '학습 회차마다(약 30분, 새 리플레이 30판) 같은 방식으로 평가한 값')
        grid = self.row(body)
        self.m_split = self.chart(grid, 0, '스킬 분배 일치도', '몬스터별 1·2·3스킬 사용 비율이 상위권과 얼마나 같은가(20턴 이상 몬스터)', height=180)
        self.m_turn = self.chart(grid, 1, '스킬 1회 적중', '그 턴에 상위권이 쓴 스킬을 맞혔나(스킬바 판독 턴, 빨강 평가)', height=180)
        grid2 = self.row(body)
        self.m_target = self.chart(grid2, 0, '대상 적중', '단일 대상 스킬로 누구를 때렸나(최근 30% 리플레이)', height=180)
        self.m_win = self.chart(grid2, 1, '승자 예측', '12턴 뒤 판세로 / 드래프트만으로 누가 이길지', height=180, pad_right=112)
        # 4) 수집량 (12-02 22:45: 한 번 잰 학습 곡선은 맨 위 고정 시험지가 대신함)
        row = self.row(body)
        self.volume_chart = self.chart(row, 0, '리플레이 수집량', '학습 회차마다 쌓인 드래프트·전투 판 수', unit='', decimals=0,
                                       columnspan=2)
        # 4b) 수집 상태 (12-03 14:4x 사용자 "전체적인 데이터 수집을 지속": 재부팅 뒤 수집기가 꺼지면 데이터가 멈추므로 드러나게)
        self.collect = tk.Frame(body, bg=BG)
        self.collect.pack(fill='x', padx=(26, 14), pady=(0, 12))
        # 5) 상대 픽 대응 승률표 (설계 34 §7.12-1, 12-03 14:4x 사용자 "대응 승률표도 바로 켜서 관리자에도 보이게")
        self.section(body, '상대 픽 대응 승률표 — 실전 드래프트 반영 중',
                     '빨1~3 리플레이 픽 순서: 상대가 A를 보여 준 뒤 고른 B의 승률 · 학습 회차마다 갱신')
        row = self.row(body)
        self.reply_auc = self.chart(row, 0, '대응표가 정확해지는 정도 — 승자 예측',
                                    '5겹 교차 AUC(50 = 동전 던지기). 파랑(대응표 더함)이 회색(외부 통계만)보다 위면 대응표가 도움. '
                                    '가로 = 쌓인 리플레이 수', height=180, unit='', decimals=1, pad_right=120)
        self.reply_pairs = self.chart(row, 1, '믿을 만한 대응 조합 수',
                                      '판수가 쌓인 (상대 A → 우리 B) 조합. 많을수록 엔진이 표를 더 믿음', height=180, unit='',
                                      decimals=0, pad_right=110)
        self.reply = tk.Frame(body, bg=BG)
        self.reply.pack(fill='x', padx=(26, 14), pady=(0, 12))
        # 5) 실전 인식 정확도 (D1, 12-02 23:43)
        self.section(body, '실전 인식 정확도 — 목표 대비', '최근 3일 실제 경기 기준(tools/claude/recog_kpi.py, 학습 회차마다) · 세 계정')
        self.recog = tk.Frame(body, bg=BG)
        self.recog.pack(fill='x', padx=(26, 14), pady=(0, 12))
        # 6) 개선 계획
        self.section(body, '개선 계획 — 승률·정확도를 올리는 순서', '설계 34 §7.10 · 상태는 data-reference/ml-roadmap.json')
        self.plan = tk.Frame(body, bg=BG)
        self.plan.pack(fill='x', padx=(26, 14), pady=(0, 22))
        ui.root.after(CHECK_MS, self.tick)

    # ---------------------------------------------------------------- layout helpers
    def row(self, body):
        f = tk.Frame(body, bg=BG)
        f.pack(fill='x', padx=(26, 14), pady=(0, 12))
        f.grid_columnconfigure(0, weight=1, uniform='chart')
        f.grid_columnconfigure(1, weight=1, uniform='chart')
        return f

    def section(self, body, title, sub):
        f = tk.Frame(body, bg=BG)
        f.pack(fill='x', padx=28, pady=(8, 8))
        self.ui.label(f, title, 13, bold=True).pack(side='left')
        self.ui.label(f, sub, 9, MUTED).pack(side='left', padx=(12, 0))

    def chart(self, parent, column, title, sub, height=210, columnspan=1, **kw):
        card = tk.Frame(parent, bg=CARD, padx=14, pady=12, highlightthickness=1, highlightbackground=LINE)
        card.grid(row=0, column=column, columnspan=columnspan, sticky='nsew',
                  padx=(0, 12) if column == 0 and columnspan == 1 else (0, 0))
        self.ui.label(card, title, 11, TEXT, True).pack(anchor='w')
        s = self.ui.label(card, sub, 8, MUTED)
        s.configure(justify='left', wraplength=400)
        s.pack(anchor='w', pady=(2, 6))
        card.bind('<Configure>', lambda e, s=s: s.configure(wraplength=max(200, e.width - 30)))
        c = LineChart(card, height=height, **kw)
        c.pack(fill='x')
        return c

    # ---------------------------------------------------------------- data
    def tick(self):
        try:
            self.check()
        finally:
            self.ui.root.after(CHECK_MS, self.tick)

    def check(self):
        """보이는 동안: 원본 서명이 바뀌었거나 마지막 읽기 뒤 5분이 지났으면 다시 읽음. 스크롤 중이면 다음 확인으로 미룸."""
        if self.loading or not self.page.winfo_ismapped():
            return False
        try:
            if not self.ui.root.tk.getboolean(self.ui.root.tk.call('::swScrollQuiet')):
                return False
        except tk.TclError:
            pass
        if self.sig is not None and time.monotonic() - self.loaded_at < REFRESH_MS / 1000 \
                and ml_metrics.signature(runtime=self.runtime) == self.sig:
            return False
        self.refresh()
        return True

    def refresh(self):
        if self.loading:
            return
        self.loading = True

        def work():
            try:
                sig = ml_metrics.signature(runtime=self.runtime)   # 읽기 전에 — 읽는 도중 바뀌면 다음 확인에서 다시
                data = ml_metrics.load(runtime=self.runtime)
                data['signature'] = sig
            except Exception as exc:  # 화면만 — 관리 동작에 영향 없음
                self.ui.root.after(0, lambda: self.fail(exc))
                return
            self.ui.root.after(0, lambda: self.render(data))
        threading.Thread(target=work, daemon=True, name='ml-view').start()

    def fail(self, exc):
        self.loading = False
        self.note.configure(text='학습 지표 읽기 실패: %s' % exc)

    def open_report(self):
        path = ml_metrics.ROOT / 'docs' / 'ml' / 'ml-report.md'
        try:
            os.startfile(str(path))
        except OSError as exc:
            self.note.configure(text='보고서 열기 실패: %s' % exc)

    # ---------------------------------------------------------------- render
    def changed(self, name, *inputs):
        """2026-12-04 (설계 12): 구역 입력이 지난번과 같으면 위젯을 다시 만들지 않음(전체 다시 만들기 = 오프라인 3~5 s 멈춤)."""
        key = repr(inputs)
        if self._last.get(name) == key:
            return False
        self._last[name] = key
        return True

    def render(self, data):
        self.loading = False
        self.data = data
        self.sig, self.loaded_at = data.get('signature', self.sig), time.monotonic()
        runs, q, rm = data['runs'], data['quality'] or {}, data['roadmap']
        tg = rm['targets']
        last_run = runs[-1]['at'] if runs else '-'
        self.note.configure(text='%s 기준 · 학습 %d회 (마지막 %s) · 리플레이 드래프트 %s · 전투 %s · 스킬바 판독 전투 %s' % (
            data['generated'].strftime('%m.%d %H:%M'), len(runs), last_run[5:16].replace('-', '.'),
            format(q.get('drafts') or 0, ','), format(q.get('battles') or 0, ','), format(q.get('v2_battles') or 0, ',')))
        if self.changed('hero', data.get('bench')):
            self.render_hero(data.get('bench'))
        if self.changed('tiles', runs, q, tg, data['recent'].get('account2'), data['rating'].get('account2'),
                        (data.get('bench') or {}).get('slopes')):
            self.render_tiles(data, tg)
        self.render_live(data)
        self.render_learning(runs, tg)
        self.render_volume(runs)
        if self.changed('collect', data.get('collectors')) and not self.update_collect(data.get('collectors')):
            self.render_collect(data.get('collectors'))
        if self.changed('replies', data.get('replies')):
            self.render_replies(data.get('replies'))
        if self.changed('recog', data.get('recognition')):
            self.render_recog(data.get('recognition'))
        if self.changed('plan', rm):
            self.render_plan(rm)

    def tile(self, column, row, title, value, sub, delta=('', MUTED), status=('', MUTED), frac=None, bar_color=SERIES[0]):
        # 2026-12-05 (설계 12, 정리 문서 §3 11번): 바로 그리지 않고 모아 둔 뒤 apply_tiles가 제자리 갱신 또는 새로 그리기
        self._tile_specs.append({'pos': (column, row), 'title': title, 'value': value, 'sub': sub, 'delta': delta,
                                 'status': status, 'frac': frac, 'bar_color': bar_color})

    @staticmethod
    def tile_shape(specs):
        return tuple((t['pos'], bool(t['status'][0]), bool(t['delta'][0]), t['frac'] is not None) for t in specs)

    def apply_tiles(self, specs):
        cells = getattr(self, '_tile_cells', None)
        shape = self.tile_shape(specs)
        try:
            if cells and cells['shape'] == shape and self.tiles.winfo_children():
                for t, w in zip(specs, cells['tiles']):
                    w['title'].configure(text=t['title'])
                    if w['status'] is not None:
                        w['status'].configure(text=t['status'][0], fg=t['status'][1])
                    w['value'].configure(text=t['value'])
                    if w['delta'] is not None:
                        w['delta'].configure(text=t['delta'][0], fg=t['delta'][1])
                    if w['bar'] is not None and (w['bar'].frac, w['bar'].color) != (t['frac'], t['bar_color']):
                        w['bar'].set(t['frac'], t['bar_color'])
                    w['sub'].configure(text=t['sub'])
                return
        except Exception:
            pass
        clear(self.tiles)
        self._tile_cells = None
        self._tile_cells = {'shape': shape, 'tiles': [self.build_tile(t) for t in specs]}

    def build_tile(self, t):
        column, row = t['pos']
        title, value, sub, delta, status, frac, bar_color = (t['title'], t['value'], t['sub'], t['delta'], t['status'],
                                                              t['frac'], t['bar_color'])
        w = {'status': None, 'delta': None, 'bar': None}
        card = tk.Frame(self.tiles, bg=CARD, padx=16, pady=12, highlightthickness=1, highlightbackground=LINE)
        card.grid(row=row, column=column, sticky='nsew', padx=(0, 12) if column < 2 else (0, 0), pady=(0, 12))
        top = tk.Frame(card, bg=CARD)
        top.pack(fill='x')
        w['title'] = self.ui.label(top, title, 9, MUTED, True)
        w['title'].pack(side='left')
        if status[0]:
            w['status'] = tk.Label(top, text=status[0], font=(FONT, 8, 'bold'), bg=CHIP_BG, fg=status[1], padx=7, pady=1)
            w['status'].pack(side='right')
        line = tk.Frame(card, bg=CARD)
        line.pack(fill='x', pady=(4, 0))
        w['value'] = self.ui.label(line, value, 22, TEXT, True)
        w['value'].pack(side='left')
        if delta[0]:
            w['delta'] = self.ui.label(line, delta[0], 9, delta[1], True)
            w['delta'].pack(side='left', padx=(10, 0), pady=(10, 0))
        if frac is not None:
            b = Bar(card)
            b.pack(fill='x', pady=(6, 2))
            b.set(frac, bar_color)
            w['bar'] = b
        s = self.ui.label(card, sub, 9, MUTED)
        s.configure(justify='left', wraplength=260)
        s.pack(anchor='w', pady=(2, 0))
        card.bind('<Configure>', lambda e, s=s: s.configure(wraplength=max(150, e.width - 34)))
        w['sub'] = s
        return w

    def render_tiles(self, data, tg):
        self._tile_specs = []
        runs = data['runs']
        name = self.ui.account_name
        # 실전 (옥절 = 목표 계정)
        rate, prev, n = data['recent'].get('account2', (None, None, 0))
        pts = [p for _, p in data['rating'].get('account2', []) if p is not None]
        if rate is None:
            self.tile(0, 0, '%s 실전 승률 · 최근 30판' % name('account2'), '-', '경기 기록 없음')
        else:
            d = delta_text(rate, prev)
            st = ('▲ 상승', GOOD) if prev is not None and rate > prev else ('▼ 하락', BAD) if prev is not None and rate < prev else ('', MUTED)
            sub = '이전 30판 %s · 승점 %s (목표 %s)' % ('%.1f%%' % prev if prev is not None else '-',
                                                     format(pts[-1], ',') if pts else '-', format(tg['okjeol_rating'], ','))
            self.tile(0, 0, '%s 실전 승률 · 최근 %d판' % (name('account2'), n), '%.1f%%' % rate, sub,
                      d, st)

        slopes = (data.get('bench') or {}).get('slopes') or {}
        bench_key = {'skill_turn': 'skill', 'target': 'target', 'win12': 'win12'}

        def metric(col, row, title, key, target, sub_fn):
            cur, prev = ml_metrics.latest(runs, key)
            if cur is None:
                self.tile(col, row, title, '-', '아직 측정 없음')
                return
            st = status_of(cur, target)
            sub = sub_fn(cur)
            if key in bench_key:
                sl = slopes.get(bench_key[key])
                sub += '\n관전 100판당 %s · %s' % ('%+.2f%%p' % sl['per100'] if sl else '-', ml_metrics.trend(sl)[0])
            self.tile(col, row, title, '%.1f%%' % cur, sub, delta_text(cur, prev), st,
                      frac=cur / target if target else None, bar_color=GOOD if cur >= target else SERIES[0])
        last = runs[-1] if runs else {}
        metric(1, 0, '스킬 분배 일치도', 'skill_split', tg['skill_split'],
               lambda v: '목표 %.0f%% · 표본 한계 %s · 전체 몬스터 %s' % (
                   tg['skill_split'], '%.1f%%' % last['skill_split_ceiling'] if last.get('skill_split_ceiling') else '-',
                   '%.1f%%' % last['skill_split_all'] if last.get('skill_split_all') else '-'))
        metric(2, 0, '스킬 1회 적중 (빨강)', 'skill_turn', tg['skill_turn'],
               lambda v: '목표 %.0f%% · 규칙(가장 높은 준비 스킬) %s' % (
                   tg['skill_turn'], '%.1f%%' % last['skill_turn_base'] if last.get('skill_turn_base') else '-'))
        metric(0, 1, '대상 적중', 'target', tg['target'],
               lambda v: '목표 %.0f%% · 규칙(집중→최저 체력) %s · 빨강 %s' % (
                   tg['target'], '%.1f%%' % last['target_base'] if last.get('target_base') else '-',
                   '%.1f%%' % last['target_v2'] if last.get('target_v2') else '-'))
        metric(1, 1, '승자 예측 · 12턴 뒤', 'win12', tg['win12'],
               lambda v: '목표 %.0f%% · 드래프트만 %s%s' % (
                   tg['win12'], '%.1f%%' % last['win_draft'] if last.get('win_draft') else '-',
                   ' · AUC %.2f' % last['win12_auc'] if last.get('win12_auc') else ''))
        q = data['quality'] or {}
        v2, goal = q.get('v2_battles'), tg['skill_bar_battles']
        if v2 is None:
            self.tile(2, 1, '수집 · 스킬바 판독 전투', '-', '수집량 기록 없음')
        else:
            self.tile(2, 1, '수집 · 스킬바 판독 전투', '%s판' % format(v2, ','),
                      '목표 %s판 · 전투당 턴 %s · 스킬 아는 턴 %s' % (
                          format(goal, ','), q.get('v2_turns_per_battle', '-'), q.get('v2_known_skill_per_battle', '-')),
                      ('목표의 %.0f%%' % (100.0 * v2 / goal), MUTED), status_of(v2, goal, near=goal * .1),
                      frac=v2 / goal, bar_color=GOOD if v2 >= goal else SERIES[0])
        self.apply_tiles(self._tile_specs)

    def _day_markers(self, days, rm):
        by_day = {}
        for c in rm.get('changes', []):
            by_day.setdefault(str(c.get('at', ''))[:10], []).append('%s %s' % (str(c.get('at', ''))[11:16], c.get('label', '')))
        out = []
        for i, d in enumerate(days):
            if d in by_day:
                out.append({'index': i, 'text': '변경 %d' % len(by_day[d]), 'detail': by_day[d]})
        return out

    def render_live(self, data):
        rm = data['roadmap']
        days = data['days']
        series = []
        for acc in ml_metrics.ACCOUNTS:
            rows = data['daily'].get(acc, [])
            vals = [round(100.0 * w / n, 1) if n else None for _, w, n in rows]
            tips = ['  (%d승 %d패)' % (w, n - w) if n else '' for _, w, n in rows]
            series.append({'name': self.ui.account_name(acc), 'color': ACCOUNT_COLOR[acc], 'values': vals, 'tip': tips,
                           'width': 3 if acc == 'account2' else 2})
        self.win_chart.set_data([day_label(d) for d in days], series,
                                refs=[{'y': 50, 'text': '50%', 'color': RULE, 'dash': (4, 4)}],
                                markers=self._day_markers(days, rm), xs_full=days, empty='월드아레나 경기 기록 없음')
        rdays = data['rating_days']
        series = []
        for acc in ml_metrics.ACCOUNTS:
            vals = [p for _, p in data['rating'].get(acc, [])]
            series.append({'name': self.ui.account_name(acc), 'color': ACCOUNT_COLOR[acc], 'values': vals,
                           'width': 3 if acc == 'account2' else 2})
        self.rating_chart.set_data([day_label(d) for d in rdays], series, markers=self._day_markers(rdays, rm),
                                   xs_full=rdays, empty='승점 기록 없음')

    def render_learning(self, runs, tg):
        def plot(chart, main, base, target, main_name, base_name, extra=None):
            sel = [r for r in runs if r.get(main) is not None]
            xs = [r['at'][11:16] for r in sel]
            def when(r):
                t = r['at'][5:16].replace('-', '.') + ' · 전투 %s' % format(r.get('battles') or 0, ',')
                if main.startswith('skill') and r.get('v2_eval'):
                    t += ' · 평가 %s %s판' % ('빨강' if r.get('tier') == 'red' else '전체', r['v2_eval'][1])
                return t
            full = [when(r) for r in sel]
            series = [{'name': main_name, 'color': SERIES[0], 'values': [r[main] for r in sel], 'width': 3}]
            if base:
                series.append({'name': base_name, 'color': RULE, 'values': [r.get(base) for r in sel], 'dash': (4, 3)})
            if extra:
                series.append({'name': extra[1], 'color': RULE, 'values': [r.get(extra[0]) for r in sel], 'dash': (1, 3)})
            chart.set_data(xs, series, refs=[{'y': target, 'text': '목표 %.0f%%' % target, 'color': TARGET,
                                              'legend': '목표', 'fit': True}],
                           xs_full=full, empty='아직 측정 없음')
        plot(self.m_split, 'skill_split', None, tg['skill_split'], '모델', '', extra=('skill_split_ceiling', '한계'))
        plot(self.m_turn, 'skill_turn', 'skill_turn_base', tg['skill_turn'], '모델', '규칙')
        plot(self.m_target, 'target', 'target_base', tg['target'], '모델', '규칙')
        plot(self.m_win, 'win12', 'win_draft', tg['win12'], '12턴 뒤', '드래프트만')

    def render_hero(self, bench):
        """고정 시험지(tools/ml/bench.py): x = 학습에 쓴 관전 전투 수, y = 같은 시험 문제의 정확도."""
        if not bench:
            clear(self.hero_chips)
            self._hero_cells = None
            self.hero_sub.configure(text='고정 시험지 기록 없음 — 다음 학습 회차(tools/ml/loop.py → bench.py)부터 쌓입니다.')
            self.hero_chart.set_data([], [], empty='고정 시험지 기록 없음')
            return
        rows = bench['rows']
        self.hero_sub.configure(text=(
            '시험 전투 %s판(스킬은 빨강 %s판)을 %s에 고정하고 학습에는 절대 쓰지 않습니다. 가로 = 학습에 쓴 관전 전투 수, '
            '세로 = 같은 시험 문제에서 시작점 대비 정확도 변화(%%p, 실제 %%는 선 끝). 선이 오른쪽 위로 가야 관전이 정확도로 '
            '이어지는 것이고, 평탄하면 데이터가 아니라 모델·특징을 바꿔야 합니다(개선 계획 A1·B2).') % (bench.get('test_all') or '-', bench.get('test_red') or '-',
                                                    str(bench.get('created', ''))[5:16].replace('-', '.')))
        icons = {'up': ('▲', GOOD), 'down': ('▼', BAD), 'flat': ('→', WARN), None: ('…', MUTED)}
        series = []
        chips = []   # 2026-12-05 (설계 12, 정리 문서 §3 11번): 칩은 모아 두었다가 제자리 갱신 또는 새로 그리기
        for k, (key, name) in enumerate(ml_metrics.BENCH_METRICS):
            absolute = [None if r.get(key) is None else round(100 * r[key], 1) for r in rows]
            got = [v for v in absolute if v is not None]
            if not got:
                continue
            # 12-02 22:55: '오르나'가 한눈에 보이게 시작점 대비 변화(%p)로 그림 — 실제 %는 선 끝 라벨·툴팁에
            vals = [None if v is None else round(v - got[0], 1) for v in absolute]
            sl = bench['slopes'].get(key)
            word, kind = ml_metrics.trend(sl)
            icon, color = icons[kind]
            series.append({'name': name, 'color': SERIES[k], 'values': vals, 'width': 3 if k == 0 else 2,
                           'tip': ['' if v is None else '  (%.1f%%)' % v for v in absolute],
                           'suffix': ' → %.1f%%' % got[-1]})
            chips.append((k, name, '  %s %s' % (icon, word), color, '  100판당 %s' % ('%+.2f%%p' % sl['per100'] if sl else '-')))
        self.apply_hero_chips(chips)
        xs = ['%s판' % format(r['train_battles'], ',') for r in rows]
        full = ['학습 %s판 (빨강 스킬바 %s) · %s %s' % (format(r['train_battles'], ','), r.get('train_red_v2', '-'),
                                                 '시작점(일부만 학습)' if str(r.get('kind', '')).startswith('seed') else '학습 회차',
                                                 r.get('run_at', '')[5:16].replace('-', '.')) for r in rows]
        self.hero_chart.set_data(xs, series, xs_full=full, xnum=[r['train_battles'] for r in rows],
                                 refs=[{'y': 0, 'text': '시작점', 'color': RULE, 'dash': (4, 4)}],
                                 empty='고정 시험지 기록 없음')

    def apply_hero_chips(self, chips):
        cells = getattr(self, '_hero_cells', None)
        shape = tuple((k, name) for k, name, _, _, _ in chips)
        try:
            if cells and cells['shape'] == shape and self.hero_chips.winfo_children():
                for (_, _, trend, color, per100), (lt, lp) in zip(chips, cells['labels']):
                    lt.configure(text=trend, fg=color)
                    lp.configure(text=per100)
                return
        except Exception:
            pass
        clear(self.hero_chips)
        self._hero_cells = None
        for c in range(2):
            self.hero_chips.grid_columnconfigure(c, weight=1, uniform='chip')
        labels = []
        for i, (k, name, trend, color, per100) in enumerate(chips):
            chip = tk.Frame(self.hero_chips, bg=CHIP_BG, padx=10, pady=4)
            chip.grid(row=i // 2, column=i % 2, sticky='ew', padx=(0, 8) if i % 2 == 0 else (0, 0), pady=(0, 6))
            tk.Frame(chip, bg=SERIES[k], width=10, height=3).pack(side='left', padx=(0, 6))
            tk.Label(chip, text=name, bg=CHIP_BG, fg=TEXT, font=(FONT, 9, 'bold')).pack(side='left')
            lt = tk.Label(chip, text=trend, bg=CHIP_BG, fg=color, font=(FONT, 9, 'bold'))
            lt.pack(side='left')
            lp = tk.Label(chip, text=per100, bg=CHIP_BG, fg=MUTED, font=(FONT, 9))
            lp.pack(side='left')
            labels.append((lt, lp))
        self._hero_cells = {'shape': shape, 'labels': labels}

    def render_volume(self, runs):
        sel = [r for r in runs if r.get('battles')]
        self.volume_chart.set_data([r['at'][11:16] for r in sel],
                                   [{'name': '드래프트', 'color': SERIES[0], 'values': [r.get('drafts') for r in sel]},
                                    {'name': '전투', 'color': SERIES[1], 'values': [r.get('battles') for r in sel]}],
                                   xs_full=[r['at'][5:16].replace('-', '.') for r in sel], empty='수집 기록 없음')

    COLLECT_COLOR = {'recording': GOOD, 'navigating': WARN, 'waiting': WARN, 'pausing': WARN, 'stopped': BAD}

    @staticmethod
    def collect_shape(cols):
        return bool(cols), tuple((acc, bool((cols or {}).get(acc)),
                                  bool(((cols or {}).get(acc) or {}).get('target') and ((cols or {}).get(acc) or {}).get('recorded') is not None))
                                 for acc in ('account2', 'account1', 'account3'))

    @staticmethod
    def collect_texts(d):
        rec, tgt = d.get('recorded'), d.get('target')
        return ('● ' + str(d.get('label')),
                '이번 수집 %s판%s · %s 갱신' % (rec if rec is not None else '-', ' / 목표 %s' % tgt if tgt else '',
                                            str(d.get('updated') or '')[11:16]))

    def update_collect(self, cols):
        """2026-12-04 (설계 12): 녹화마다 바뀌는 판수·상태는 위젯을 새로 만들지 않고 글자·색·막대만 바꿈(모양이 같을 때)."""
        cells = getattr(self, '_collect_cells', None)
        if not cells or cells.get('shape') != self.collect_shape(cols) or not self.collect.winfo_children():
            return False
        for acc, w in cells['acc'].items():
            d = cols[acc]
            chip, line = self.collect_texts(d)
            w['chip'].configure(text=chip, fg=self.COLLECT_COLOR.get(d.get('state'), MUTED))
            w['line'].configure(text=line)
            if w['bar'] is not None:
                w['bar'].set(min(1.0, d['recorded'] / d['target']), SERIES[0])
        return True

    def render_collect(self, cols):
        clear(self.collect)
        self._collect_cells = {'shape': self.collect_shape(cols), 'acc': {}}
        card = tk.Frame(self.collect, bg=CARD, padx=16, pady=10, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill='x')
        top = tk.Frame(card, bg=CARD)
        top.pack(fill='x', pady=(0, 6))
        self.ui.label(top, '리플레이 수집 상태', 11, TEXT, True).pack(side='left')
        self.ui.label(top, '정지면 데이터가 늘지 않음 — PC 재시작 뒤에는 수집기를 다시 켜야 함', 8, MUTED).pack(side='left', padx=(10, 0))
        if not cols:
            self.ui.label(card, '수집기 기록 없음', 10, MUTED).pack(anchor='w')
            return
        grid = tk.Frame(card, bg=CARD)
        grid.pack(fill='x')
        for c in range(3):
            grid.grid_columnconfigure(c, weight=1, uniform='collect')
        for c, acc in enumerate(('account2', 'account1', 'account3')):
            d = cols.get(acc)
            cell = tk.Frame(grid, bg=CARD)
            cell.grid(row=0, column=c, sticky='ew', padx=(0, 14))
            head = tk.Frame(cell, bg=CARD)
            head.pack(fill='x')
            self.ui.label(head, self.ui.account_name(acc), 10, TEXT, True).pack(side='left')
            if not d:
                self.ui.label(cell, '기록 없음', 9, MUTED).pack(anchor='w')
                continue
            color = self.COLLECT_COLOR.get(d.get('state'), MUTED)
            chip_text, line_text = self.collect_texts(d)
            chip = tk.Label(head, text=chip_text, font=(FONT, 8, 'bold'), bg=CHIP_BG, fg=color, padx=6)
            chip.pack(side='left', padx=(8, 0))
            rec, tgt = d.get('recorded'), d.get('target')
            line = self.ui.label(cell, line_text, 9, MUTED)
            line.pack(anchor='w')
            bar = None
            if tgt and rec is not None:
                bar = Bar(cell)
                bar.pack(fill='x', pady=(3, 0))
                bar.set(min(1.0, rec / tgt), SERIES[0])
            self._collect_cells['acc'][acc] = {'chip': chip, 'line': line, 'bar': bar}

    def render_replies(self, rp):
        hist = (rp or {}).get('history') or []
        xs = [str(h.get('at') or '')[5:16].replace('-', '.') for h in hist]
        xn = [h.get('matches') for h in hist]
        xnum = xn if xn and all(isinstance(v, (int, float)) for v in xn) and len(set(xn)) == len(xn) else None
        pct = lambda v: None if v is None else round(100 * float(v), 1)
        self.reply_auc.set_data(xs, [{'name': '외부 통계만', 'color': RULE, 'dash': (4, 3), 'values': [pct(h.get('auc_data')) for h in hist]},
                                     {'name': '+ 대응표', 'color': SERIES[0], 'values': [pct(h.get('auc_reply')) for h in hist]}],
                                xs_full=['%s · 리플레이 %s판' % (x, n) for x, n in zip(xs, xn)], xnum=xnum,
                                empty='학습 회차마다 기록됩니다')
        top = max([h.get('pairs_20') or 0 for h in hist] + [10])    # counts: axis from 0 (auto padding showed -100)
        step = nice_step(top / 4)
        self.reply_pairs.set_data(xs, [{'name': '20판 이상', 'color': SERIES[0], 'values': [h.get('pairs_20') for h in hist]},
                                       {'name': '50판 이상', 'color': SERIES[1], 'values': [h.get('pairs_50') for h in hist]}],
                                  xs_full=['%s · 리플레이 %s판' % (x, n) for x, n in zip(xs, xn)], xnum=xnum,
                                  y_range=(0, math.ceil(top * 1.06 / step) * step), empty='학습 회차마다 기록됩니다')
        model = self.reply_model(rp, hist)
        # 2026-12-05 (설계 12, 정리 문서 §3 11번): 학습 회차마다 대응표 글자만 바뀌면 위젯을 새로 만들지 않음
        # (다시 만들기 0.39 s 중 다시 그리기 0.36 s — 회차 끝 멈춤의 가장 큰 몫). 모양이 다르거나 실패하면 전체 그리기.
        try:
            if self.update_replies(model):
                return
        except Exception:
            pass
        self.build_replies(model)

    @staticmethod
    def reply_model(rp, hist):
        """대응표 구역에 보일 글자(모양 + 글자). 위젯과 무관 — 제자리 갱신과 전체 그리기가 같은 값을 씀."""
        # 2026-12-03 16:1x (설계 34 §7.13, 사용자 "데이터 분석이나 처리가 이상하면 절대 안 돼"): 학습 데이터 검증 수치
        chk = (hist[-1].get('check') if hist else None) or {}
        chk_text = ('데이터 검증 — 픽 순서 확인 %d판 (어긋남 %d) · 속성 다시 읽어 고친 칸 %d · '
                    '확인 못 해 학습에서 뺀 판 %d' % (chk.get('pick_ok', 0), chk.get('pick_order_bad', 0),
                                              chk.get('reread_fixed_slots', 0), chk.get('excluded', 0))) if chk else None
        rows = []
        for row in (rp or {}).get('first_reply') or []:
            cells = []
            for key, good in (('best', True), ('worst', False)):
                # 12-03 14:49: two per column (a third overflowed), and only the right side of 50% (a 58% reply sat
                # under 승률 낮은 대응) — also for tables built before response_pick.summary was fixed
                shown = [x for x in row.get(key) or [] if (2 * x['wins'] > x['games']) == good
                         and 2 * x['wins'] != x['games']][:2]
                cells.append([(' %s %.0f%%' % (x['name'], 100.0 * x['wins'] / max(1, x['games'])),
                               ' %d/%d' % (x['wins'], x['games'])) for x in shown])
            rows.append(('%s  %d판 · %.0f%%' % (row['name'], row['games'], 100.0 * row['first_wins'] / max(1, row['games'])),
                         cells))
        rel = (rp or {}).get('reliable') or []
        rel_text = ('판수 많은 대응(30판+) 승률 상위: ' + ' · '.join(
            '%s 상대 → %s %.0f%% (%d/%d)' % (x['vs'], x['pick'], 100.0 * x['wins'] / max(1, x['games']), x['wins'], x['games'])
            for x in rel[:5])) if rel else None
        foot = ('판수가 적은 칸(10여 판)은 운의 영향이 큼 — 엔진은 판수만큼만 믿음(가상 20판 50%%를 섞고 한 조합 ±10%%p 상한) · '
                '표 %s · 리플레이 %s판 · 20판+ 조합 %s개' % (str((rp or {}).get('built') or '-')[5:].replace('-', '.'),
                                                 format((rp or {}).get('matches') or 0, ','), (rp or {}).get('pairs_20') or 0))
        shape = (chk_text is not None, len(rows), tuple(tuple(len(c) for c in cells) for _, cells in rows), rel_text is not None)
        return {'shape': shape, 'chk': chk_text, 'rows': rows, 'rel': rel_text, 'foot': foot}

    def update_replies(self, model):
        cells = getattr(self, '_reply_cells', None)
        if not cells or cells['shape'] != model['shape'] or not model['rows'] or not self.reply.winfo_children():
            return False
        if cells['chk'] is not None:
            cells['chk'].configure(text=model['chk'])
        for (head, items), (head_text, texts) in zip(cells['rows'], model['rows']):
            head.configure(text=head_text)
            for cell_items, cell_texts in zip(items, texts):
                for (name, count), (name_text, count_text) in zip(cell_items, cell_texts):
                    name.configure(text=name_text)
                    count.configure(text=count_text)
        if cells['rel'] is not None:
            cells['rel'].configure(text=model['rel'])
        cells['foot'].configure(text=model['foot'])
        return True

    def build_replies(self, model):
        clear(self.reply)
        self._reply_cells = None
        cells = {'shape': model['shape'], 'chk': None, 'rows': [], 'rel': None, 'foot': None}
        if model['chk'] is not None:
            cells['chk'] = self.ui.label(self.reply, model['chk'], 9, MUTED)
            cells['chk'].pack(anchor='w', pady=(0, 6))
        card = tk.Frame(self.reply, bg=CARD, padx=16, pady=10, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill='x')
        if not model['rows']:
            self.ui.label(card, '아직 표 없음 — 다음 학습 회차에 만들어집니다', 10, MUTED).pack(anchor='w')
            return
        card.grid_columnconfigure(1, weight=1, uniform='reply')
        card.grid_columnconfigure(2, weight=1, uniform='reply')
        for c, text in enumerate(('선픽 (판수 · 선픽 쪽 승률)', '승률 높은 대응 (후픽 2·3번째, 대응한 쪽 승률)', '승률 낮은 대응')):
            self.ui.label(card, text, 9, MUTED, True).grid(row=0, column=c, sticky='w', padx=(0, 16), pady=(0, 6))

        def item(parent, texts, good):
            f = tk.Frame(parent, bg=CARD)
            f.pack(side='left', padx=(0, 12))
            tk.Label(f, text='▲' if good else '▼', font=(FONT, 8, 'bold'), bg=CARD, fg=GOOD if good else BAD).pack(side='left')
            name = self.ui.label(f, texts[0], 10, TEXT, True)
            name.pack(side='left')
            count = self.ui.label(f, texts[1], 8, MUTED)
            count.pack(side='left')
            return name, count
        for r, (head_text, texts) in enumerate(model['rows'], 1):
            head = self.ui.label(card, head_text, 10, TEXT, True)
            head.grid(row=r, column=0, sticky='w', padx=(0, 16), pady=3)
            items = []
            for c, (good, cell_texts) in enumerate(zip((True, False), texts), 1):
                cell = tk.Frame(card, bg=CARD)
                cell.grid(row=r, column=c, sticky='w', padx=(0, 16), pady=3)
                if cell_texts:
                    items.append([item(cell, t, good) for t in cell_texts])
                else:
                    items.append([])
                    self.ui.label(cell, '—', 10, MUTED).pack(side='left')
            cells['rows'].append((head, items))
        n = len(model['rows']) + 1
        if model['rel'] is not None:
            lab = self.ui.label(card, model['rel'], 9, TEXT)
            lab.configure(justify='left', wraplength=900)
            lab.grid(row=n, column=0, columnspan=3, sticky='w', pady=(8, 0))
            card.bind('<Configure>', lambda e, l=lab: l.configure(wraplength=max(300, e.width - 40)), add='+')
            cells['rel'] = lab
        cells['foot'] = self.ui.label(card, model['foot'], 8, MUTED)
        cells['foot'].grid(row=n + 1, column=0, columnspan=3, sticky='w', pady=(6, 0))
        self._reply_cells = cells

    def render_recog(self, rec):
        # 2026-12-05 (설계 12, 정리 문서 §3 11번): 측정값만 바뀌면 글자·색·막대만 고침. 모양이 다르거나 실패하면 전체 그리기.
        model = self.recog_model(rec, self.ui.account_name)
        try:
            if self.update_recog(model):
                return
        except Exception:
            pass
        self.build_recog(model)

    RECOG_ACCS = ('account2', 'account1', 'account3')

    @classmethod
    def recog_model(cls, rec, account_name):
        """인식 지표 구역에 보일 글자·색·막대 값(위젯과 무관)."""
        if not rec:
            return {'shape': None}
        heads = []
        for acc in cls.RECOG_ACCS:
            n = (rec.get('games') or {}).get(acc)
            heads.append('%s%s' % (account_name(acc), ' · %s판' % n if n else ''))
        rows = []
        for label, target, higher, vals in rec['rows']:
            cells = []
            for acc in cls.RECOG_ACCS:
                v = vals.get(acc)
                if v is None:
                    cells.append(None)
                    continue
                if higher:
                    status = status_of(v, target)
                    frac = v / target if target else None
                else:   # lower is better (오인식)
                    status = ('● 달성', GOOD) if v <= target else ('● 근접', WARN) if v <= target * 2 else ('● 미달', BAD)
                    frac = min(1.0, target / v) if v else 1.0
                cells.append(('%.1f%%' % v, status[0], status[1], frac))
            rows.append(('%s (%s %.0f%%)' % (label, '≥' if higher else '≤', target), cells))
        foot = '측정 %s (%s부터) · 오인식은 낮을수록 좋음 · 막대 = 목표까지 비율' % (
            str(rec.get('at') or '')[5:16].replace('-', '.'), rec.get('since') or '-')
        shape = (len(rows), tuple(tuple(c is None for c in cells) for _, cells in rows))
        return {'shape': shape, 'heads': heads, 'rows': rows, 'foot': foot}

    def update_recog(self, model):
        cells = getattr(self, '_recog_cells', None)
        if not cells or model['shape'] is None or cells['shape'] != model['shape'] or not self.recog.winfo_children():
            return False
        for lab, text in zip(cells['heads'], model['heads']):
            lab.configure(text=text)
        for (head, widgets), (head_text, values) in zip(cells['rows'], model['rows']):
            head.configure(text=head_text)
            for w, v in zip(widgets, values):
                if w is None:
                    continue
                value, chip, bar = w
                value.configure(text=v[0])
                chip.configure(text=v[1], fg=v[2])
                if (bar.frac, bar.color) != (v[3], v[2]):
                    bar.set(v[3], v[2])
        cells['foot'].configure(text=model['foot'])
        return True

    def build_recog(self, model):
        clear(self.recog)
        self._recog_cells = None
        card = tk.Frame(self.recog, bg=CARD, padx=16, pady=10, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill='x')
        if model['shape'] is None:
            self.ui.label(card, '아직 측정 없음 — 다음 학습 회차에 기록됩니다', 10, MUTED).pack(anchor='w')
            return
        cells = {'shape': model['shape'], 'heads': [], 'rows': [], 'foot': None}
        for c in range(1, 4):
            card.grid_columnconfigure(c, weight=1, uniform='recog')
        self.ui.label(card, '항목 (목표)', 9, MUTED, True).grid(row=0, column=0, sticky='w', padx=(0, 16), pady=(0, 6))
        for c, text in enumerate(model['heads'], 1):
            lab = self.ui.label(card, text, 9, MUTED, True)
            lab.grid(row=0, column=c, sticky='w', padx=(0, 14), pady=(0, 6))
            cells['heads'].append(lab)
        for r, (head_text, values) in enumerate(model['rows'], 1):
            head = self.ui.label(card, head_text, 10, TEXT, True)
            head.grid(row=r, column=0, sticky='w', padx=(0, 16), pady=4)
            widgets = []
            for c, v in enumerate(values, 1):
                cell = tk.Frame(card, bg=CARD)
                cell.grid(row=r, column=c, sticky='ew', padx=(0, 14), pady=4)
                if v is None:
                    self.ui.label(cell, '—', 10, MUTED).pack(anchor='w')
                    widgets.append(None)
                    continue
                top = tk.Frame(cell, bg=CARD)
                top.pack(fill='x')
                value = self.ui.label(top, v[0], 11, TEXT, True)
                value.pack(side='left')
                chip = tk.Label(top, text=v[1], font=(FONT, 8, 'bold'), bg=CHIP_BG, fg=v[2], padx=6)
                chip.pack(side='left', padx=(8, 0))
                bar = Bar(cell)
                bar.pack(fill='x', pady=(3, 0))
                bar.set(v[3], v[2])
                widgets.append((value, chip, bar))
            cells['rows'].append((head, widgets))
        cells['foot'] = self.ui.label(card, model['foot'], 8, MUTED)
        cells['foot'].grid(row=len(model['rows']) + 1, column=0, columnspan=4, sticky='w', pady=(6, 0))
        self._recog_cells = cells

    def render_plan(self, rm):
        clear(self.plan)
        names = {'done': ('● 완료', GOOD), 'doing': ('● 진행 중', WARN), 'todo': ('○ 대기', MUTED),
                 'hold': ('◐ 보류', MUTED)}   # 12-02 §7.11: tried, gate not passed
        card = tk.Frame(self.plan, bg=CARD, padx=16, pady=10, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill='x')
        card.grid_columnconfigure(2, weight=1)
        items = rm.get('plan', [])
        if not items:
            self.ui.label(card, '계획 없음 (data-reference/ml-roadmap.json)', 10, MUTED).grid(row=0, column=0, sticky='w')
            return
        for r, it in enumerate(items):
            text, color = names.get(it.get('status'), ('○ 대기', MUTED))
            pady = (0 if r == 0 else 6, 6)
            if r:
                tk.Frame(card, bg=LINE, height=1).grid(row=2 * r - 1, column=0, columnspan=4, sticky='ew')
            tk.Label(card, text=text, font=(FONT, 8, 'bold'), bg=CHIP_BG, fg=color, width=8, pady=2).grid(
                row=2 * r, column=0, sticky='nw', pady=pady, padx=(0, 12))
            self.ui.label(card, '%s · %s' % (it.get('id', ''), it.get('area', '')), 9, MUTED, True).grid(
                row=2 * r, column=1, sticky='nw', pady=pady, padx=(0, 12))
            mid = tk.Frame(card, bg=CARD)
            mid.grid(row=2 * r, column=2, sticky='ew', pady=pady)
            self.ui.label(mid, it.get('title', ''), 10, TEXT, True).pack(anchor='w')
            d = self.ui.label(mid, it.get('detail', ''), 9, MUTED)
            d.configure(justify='left', wraplength=430)
            d.pack(anchor='w')
            if it.get('result'):      # 12-02 §7.11: what the last attempt measured
                res = self.ui.label(mid, '결과: ' + it['result'], 9, TEXT)
                res.configure(justify='left', wraplength=430)
                res.pack(anchor='w', pady=(2, 0))
            g = self.ui.label(card, it.get('goal', ''), 9, TEXT)
            g.configure(justify='right', wraplength=230, anchor='e')
            g.grid(row=2 * r, column=3, sticky='ne', pady=pady, padx=(12, 0))
