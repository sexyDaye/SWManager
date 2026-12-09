"""World Arena threat overlay (design 25 §11.2, O1; 2026-11-25).

User: "위험도를 플레이어 바로위에 덮어씌워서 수치가 보이게하는건 어려운지?" — draws every enemy's live
threat and kill rank right above its HP bar, on top of the account's MuMu game view.

Reads data-runtime/wa-threat-live-<account>.json (written by swmanager/wa_threat_live.py on every
own-turn frame) every 100 ms. The window is borderless, always on top, colour-keyed transparent,
click-through and never takes focus (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE), so it
cannot block anything; the bot's input goes through adb anyway. Hidden when the file is older
than 2 s (not our turn / no match). Game area = swmanager.windows_input.viewport() of the
account's configured window (title_regex, client insets, 16:9).

Usage: .venv/Scripts/python.exe tools/wa_threat_overlay.py account2 [--demo]
"""
import ctypes
import json
import sys
import time
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from swmanager.windows_input import WindowsDesktop, resolve_window, viewport  # noqa: E402

KEY = '#010203'                     # transparent colour key
GWL_EXSTYLE = -20
WS_EX = 0x00080000 | 0x00000020 | 0x08000000 | 0x00000080   # layered, transparent, noactivate, toolwindow
STALE = 20.0          # live file is written on our turns only; enemy turns in between must not blank it
RANK = '①②③④⑤'


def colour(t):
    return '#ff3b30' if t >= 55 else '#ff9500' if t >= 40 else '#ffd60a' if t >= 28 else '#c7c7cc'


class Overlay:
    def __init__(self, account, demo=False):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
        cfg = json.loads((ROOT / 'manager-config.json').read_text(encoding='utf8'))
        acc = next(a for a in cfg['accounts'] if a.get('id') == account)
        self.settings = acc['window']
        self.account = account
        self.demo = demo
        self.live = ROOT / 'data-runtime' / ('wa-threat-live-%s.json' % account)
        self.desktop = WindowsDesktop()
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes('-topmost', True)
        self.root.configure(bg=KEY)
        self.root.wm_attributes('-transparentcolor', KEY)
        self.canvas = tk.Canvas(self.root, bg=KEY, highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self.root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX)
        self.rect = None

    def power(self, data):
        """Power balance of the current match: last snapshot of data-runtime/wa-matchlog/<match>.jsonl
        (written once per own turn). 2026-11-25 user: "상대방 파워밸런스 숫자는 왜 안보이니"."""
        match = (data or {}).get('match')
        if not match:
            return None
        path = ROOT / 'data-runtime' / 'wa-matchlog' / ('%s.jsonl' % ''.join(c if c.isalnum() or c in '._-' else '_' for c in match))
        try:
            with open(path, 'rb') as fh:
                fh.seek(0, 2)
                fh.seek(max(0, fh.tell() - 20000))
                lines = fh.read().decode('utf8', 'ignore').splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            if '"power"' in line:
                try:
                    return json.loads(line).get('power')
                except ValueError:
                    continue
        return None

    def game_rect(self):
        win = resolve_window(self.desktop.windows(), self.settings)
        return viewport(win, self.settings)

    def payload(self):
        if self.demo:
            return {'at': time.time(), 'enemies': [
                {'point': [560, 170], 'threat': 66.4, 'rank': 1, 'name_ko': '올리버', 'tier': 'D1', 'main_ready': 1.0},
                {'point': [700, 200], 'threat': 41.0, 'rank': 2, 'name_ko': '우사', 'tier': 'D3', 'main_ready': .4},
                {'point': [820, 240], 'threat': 20.0, 'rank': None, 'name_ko': None, 'invincible': True}]}
        try:
            data = json.loads(self.live.read_text(encoding='utf8'))
        except (OSError, ValueError):
            return None
        return data if time.time() - data.get('at', 0) <= STALE else None

    def heartbeat(self):
        """2026-11-30 17:30 (user: 이 두 계정은 왜 파워밸런스 안 떠): the 10:39 overlays of 다에·희옥 were alive but drew
        nothing, and the manager never replaced them (it only checked that a process existed). A heartbeat file every
        2 s lets rta_local.__main__._start_overlays replace a frozen overlay."""
        now = time.time()
        if now - getattr(self, '_beat', 0) >= 2:
            self._beat = now
            try:
                (ROOT / 'data-runtime' / ('overlay-%s.alive' % self.account)).write_text(str(now), encoding='utf8')
            except OSError:
                pass

    def tick(self):
        self.heartbeat()
        try:
            rect = self.game_rect()
        except Exception:
            rect = None
        self.canvas.delete('all')
        data = self.payload() if rect else None
        if rect and rect != self.rect:
            l, t, r, b = rect
            self.root.geometry('%dx%d+%d+%d' % (r - l, b - t, l, t))
            self.rect = rect
        if data and rect:
            l, t, r, b = rect
            sx, sy = (r - l) / 1000.0, (b - t) / 562.0
            pw = self.power(data) if not self.demo else {'ours': 63.0, 'theirs': 41.0, 'balance': 22.0, 'causes': ['아군 빙결 3', '에레시온 용의 숨결 게이지 흡수 준비']}
            if pw:
                bal = pw.get('balance', 0) or 0
                text = '파워  우리 %.0f  :  상대 %.0f   (%+.0f)' % (pw.get('ours', 0), pw.get('theirs', 0), bal)
                fill = '#34c759' if bal >= 10 else '#ff3b30' if bal <= -10 else '#ffd60a'
                size = max(12, int(16 * sx))
                x, y = 500 * sx, 22 * sy          # top centre: clear of the enemy HP bars
                for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                    self.canvas.create_text(x + dx, y + dy, text=text, fill='#000001', font=('Malgun Gothic', size, 'bold'))
                self.canvas.create_text(x, y, text=text, fill=fill, font=('Malgun Gothic', size, 'bold'))
                # §15.3 (2026-11-26): why the balance moved — enemy control ready / our units controlled.
                causes = ' · '.join(pw.get('causes') or [])
                if causes:
                    cs = max(10, int(12 * sx))
                    y2 = y + size + 6
                    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                        self.canvas.create_text(x + dx, y2 + dy, text=causes, fill='#000001', font=('Malgun Gothic', cs, 'bold'))
                    self.canvas.create_text(x, y2, text=causes, fill='#ff9f0a', font=('Malgun Gothic', cs, 'bold'))
            for e in data.get('enemies', []):
                pt = e.get('point')
                if not pt:
                    continue
                x, y = pt[0] * sx, (pt[1] - 45) * sy
                if e.get('invincible'):
                    text, fill = '무적', '#8e8e93'
                else:
                    rank = e.get('rank')
                    # 2026-11-29 (user: 화면을 줄이면 이름이 안 뜨고 점수만): the name is on the outlined main line, so it
                    # stays readable at any window size; the small second line keeps tier / main-skill readiness only.
                    text = '%s %.0f %s' % (RANK[rank - 1] if rank and rank <= 5 else '', e.get('threat', 0), e.get('name_ko') or '')
                    fill = colour(e.get('threat', 0))
                size = max(13, int(18 * sx))
                for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):       # dark outline for readability
                    self.canvas.create_text(x + dx, y + dy, text=text, fill='#000001',
                                            font=('Malgun Gothic', size, 'bold'))
                self.canvas.create_text(x, y, text=text, fill=fill, font=('Malgun Gothic', size, 'bold'))
                sub = ' '.join(v for v in (e.get('tier') or '',
                                           ('메인 %d%%' % (e['main_ready'] * 100)) if e.get('main_ready') is not None else '') if v)
                if sub:
                    self.canvas.create_text(x, y + size + 4, text=sub, fill='#ffffff',
                                            font=('Malgun Gothic', max(9, size // 2)))
        self.root.after(100, self.tick)

    def run(self):
        self.tick()
        self.root.mainloop()


if __name__ == '__main__':
    Overlay(sys.argv[1] if len(sys.argv) > 1 else 'account2', demo='--demo' in sys.argv).run()
