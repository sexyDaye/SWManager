"""Village shop purchases and full-building collection, all accounts (design 44).

User 2026-12-16 16:0x: "상점이 일반상점은 1시간 길드상점은 4시간인가 단위로 갱신이되는데 그중에서 신비의 소환서,
각인된 소환서, 빛과 어둠의 소환서 조각, 전설의 소환서 조각, 그리고 6성 짝수룬들중 공격속도 체퍼 방퍼 치피 등이 뜨면
구매하고 / 그리고 번개나 크리스탈 건물이 가득차면 클릭해서 수령하도록".

Only from the idle village (the same conditions as the hourly mailbox):
  * a 'MAX' bubble over the energy building (lightning) or a crystal mine (red gem) -> tap it (collected in place,
    the building is not selected; 2026-12-16 다에 energy 3 -> 63, crystals 901 -> 904). Mana bubbles are left alone.
  * a red chest over a building marks a shop with stock that was not looked at yet (it disappears once the shop is
    opened, so it comes back with every refresh: magic shop 1 h, guild magic shop 4 h). Tap it -> the building is
    selected -> '구매' -> the window title must read 마법 상점 / 길드 마법 상점 -> each cell that can be wanted
    (no stars, or six yellow stars) is opened -> OCR of the item window -> wanted: the price must carry the blue
    mana icon -> '구매' -> the confirmation '◆N에 구입하시겠습니까?' must show the same price and the mana icon -> '예'.
    Anything else: '취소' / '아니오'. The refresh button (crystals / guild points) is never touched.
Crystals: read on the village HUD before a shop is opened and after the run; a drop pauses the account.
"""
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

LOG = logging.getLogger('swmanager')
SIZE = (1000, 562)
OCR_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='village-ocr')
COLS = (658, 745, 833, 920)
ROWS = {'magic': (187, 302, 417), 'guild': (232, 365)}
SHOP_CLOSE = (962, 46)
MENU_BUY = (751, 512)
CRYSTAL_BOX = (870, 118, 990, 145)        # village HUD crystal count
TEXT = {'menu_buy_word', 'magic_title', 'guild_title', 'shop_close', 'refresh_word', 'popup_cancel',
        'popup_buy_word', 'confirm_yes', 'confirm_no', 'sold'}
WANT_ITEMS = ('신비의소환서', '각인', '빛과어둠의소환서', '전설의소환서')
GUILD_HEADER = re.compile(r'드원|구매한|\d+/30')
WANT_MAIN = {'공격속도': False, '체력': True, '방어력': True, '치명피해': True}   # name -> must be a percentage
SCAN_SECONDS = 20
RUN_TIMEOUT = 300
MAX_CHESTS = 3
MAX_BUBBLES = 6


def ocr(image):
    from .daily_missions import ocr_lines
    return ocr_lines(image)


def squash(text):
    return re.sub(r'\s+', '', text or '')


def number(text):
    digits = re.sub(r'[^0-9]', '', text or '')
    return int(digits) if digits else None


def decide(lines, stars):
    """Item window OCR lines (+ yellow star count of its cell) -> (buy, reason)."""
    rows = sorted(lines, key=lambda l: l['words'][0]['y'])
    # 2026-12-17: in the guild magic shop the item window starts with '구매한 길드원 0/30' above the name; that line
    # was taken as the title ('매한길드원[071뙤', '된卜낄드원0/30'), so no guild item could be read or bought.
    rows = [l for l in rows if not GUILD_HEADER.search(squash(l['text']))]
    if not rows:
        return False, 'no text'
    title = squash(rows[0]['text'])
    if '룬' in title:
        m = re.search(r'\(([1-6])\)', title)
        slot = int(m.group(1)) if m else None
        if slot is None:
            return False, 'rune slot unread: ' + title
        if slot % 2:
            return False, 'rune slot %d' % slot
        if stars != 6:
            return False, 'rune %s stars' % stars
        main = next((squash(l['text']) for l in rows[1:] if '+' in l['text']), '')
        m = re.match(r'(.+?)\+(\d+)(%?)', main)
        if not m:
            return False, 'rune main unread: ' + main
        name, percent = m.group(1), m.group(3) == '%'
        if name not in WANT_MAIN:
            return False, 'rune main ' + main
        if WANT_MAIN[name] and not percent:
            return False, 'rune main flat ' + main
        return True, 'rune (%d) 6* %s' % (slot, main)
    for want in WANT_ITEMS:
        if want in title:
            return True, title
    return False, title


class VillageVision:
    def __init__(self, directory):
        root = Path(directory) / 'templates' / 'village_tasks'
        self.boxes = {k: v['box'] for k, v in json.loads((root / 'boxes.json').read_text(encoding='utf8')).items()}
        self.templates = {k: np.asarray(Image.open(root / (k + '.png')).convert('RGB')) for k in self.boxes}
        self.edges = {k: cv2.Canny(t, 60, 150) for k, t in self.templates.items()}

    @staticmethod
    def norm(image):
        return np.asarray(image.convert('RGB').resize(SIZE, Image.Resampling.LANCZOS))

    def score(self, im, name, area=None, margin=10):
        """Best match inside `area` (default: the recorded box +- margin) -> (score, centre)."""
        if area is None:
            x1, y1, x2, y2 = self.boxes[name]
            area = (max(0, x1 - margin), max(0, y1 - margin), x2 + margin, y2 + margin)
        ax1, ay1, ax2, ay2 = area
        a = im[ay1:ay2, ax1:ax2]
        t = self.templates[name]
        if a.shape[0] < t.shape[0] or a.shape[1] < t.shape[1]:
            return 0.0, None
        if name in TEXT:
            r = cv2.matchTemplate(cv2.Canny(a, 60, 150), self.edges[name], cv2.TM_CCOEFF_NORMED)
            _, s, _, (x, y) = cv2.minMaxLoc(r)
        else:
            r = cv2.matchTemplate(a.astype(np.float32), t.astype(np.float32), cv2.TM_SQDIFF)
            _, _, (x, y), _ = cv2.minMaxLoc(r)
            s = 1 - float(np.mean(np.abs(a[y:y + t.shape[0], x:x + t.shape[1]].astype(np.float32) - t))) / 255
        return float(s), [ax1 + x + t.shape[1] // 2, ay1 + y + t.shape[0] // 2]

    def hit(self, im, name, minimum, area=None):
        s, p = self.score(im, name, area)
        return p if s >= minimum else None

    # -- village -----------------------------------------------------------
    AREA = (140, 40, 880, 470)

    @staticmethod
    def blocked(p):
        """HUD and menus over the village: never a building there."""
        x, y = p
        return (x < 150 or y < 58 or y > 455 or (x < 300 and y < 105) or (x > 850 and y < 340)
                or (x > 480 and y > 440))

    SCALES = (0.75, 0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15)

    def find(self, im, name, minimum, limit=6):
        """Village icons at every zoom (2026-12-16: 옥절's village is drawn ~0.9 of 다에's)."""
        x1, y1, x2, y2 = self.AREA
        a = im[y1:y2, x1:x2].astype(np.float32)
        base = self.templates[name].astype(np.float32)
        peaks = []
        for scale in self.SCALES:
            t = cv2.resize(base, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            r = cv2.matchTemplate(a, t, cv2.TM_CCOEFF_NORMED)
            for _ in range(limit):
                _, s, _, (x, y) = cv2.minMaxLoc(r)
                if s < minimum:
                    break
                peaks.append((float(s), [x1 + x + t.shape[1] // 2, y1 + y + t.shape[0] // 2], scale))
                r[max(0, y - 12):y + 12, max(0, x - 12):x + 12] = -1
        out = []
        for s, p, scale in sorted(peaks, key=lambda q: -q[0]):
            if self.blocked(p) or any(abs(p[0] - q['point'][0]) < 18 and abs(p[1] - q['point'][1]) < 18 for q in out):
                continue
            out.append({'point': p, 'score': round(s, 3), 'scale': scale})
            if len(out) >= limit:
                break
        return out

    def max_label(self, im, p, scale):
        """'MAX' under a bubble icon -> colour match score (2026-12-16 frames: MAX 0.78-1.0, none 0.19-0.25).
        옥절: a bubble without MAX sits on the yellow energy crystal, so yellow pixels alone are not enough."""
        x, y = p
        a = im[y + int(4 * scale):y + int(40 * scale), max(0, x - int(36 * scale)):x + int(36 * scale)].astype(np.float32)
        base = self.templates['max_word'].astype(np.float32)
        best = 0.0
        for k in (0.75, 0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1):
            t = cv2.resize(base, None, fx=scale * k, fy=scale * k, interpolation=cv2.INTER_AREA)
            if a.shape[0] < t.shape[0] or a.shape[1] < t.shape[1]:
                continue
            _, s, _, _ = cv2.minMaxLoc(cv2.matchTemplate(a, t, cv2.TM_CCOEFF_NORMED))
            best = max(best, float(s))
        return round(best, 3)

    def bubbles(self, im):
        out = []
        for kind, name in (('energy', 'bolt'), ('crystal', 'gem')):
            for f in self.find(im, name, .78):
                m = self.max_label(im, f['point'], f['scale'])
                if m >= .55:
                    out.append({'kind': kind, 'point': f['point'], 'score': f['score'], 'max': m})
        return out

    def chests(self, im):
        return [f['point'] for f in self.find(im, 'chest', .85, limit=4)]

    def menu_buy(self, im):
        return self.hit(im, 'menu_buy_word', .55)

    # -- shop --------------------------------------------------------------
    @staticmethod
    def cell_stars(im, cx, cy):
        """Yellow star count on a shop cell; None when the stars do not line up (monster art behind)."""
        a = im[cy - 31:cy - 17, cx - 34:cx + 32].astype(int)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        def parts(mask):
            st = cv2.connectedComponentsWithStats(mask.astype(np.uint8))[2][1:]
            return [s for s in st if s[4] >= 8]
        white = parts((r > 200) & (g > 200) & (b > 200))
        yellow = parts((r > 200) & (g > 150) & (b < 110))
        if not yellow:
            return -1 if white else 0           # -1: white (monster) stars
        width = max(s[0] + s[2] for s in yellow) - min(s[0] for s in yellow)
        n = len(yellow)
        return n if abs(width - (9 * n - 1)) <= 4 else None

    def shop(self, im):
        if not self.hit(im, 'shop_close', .55):
            return None
        if self.hit(im, 'guild_title', .55):
            return 'guild'
        if self.hit(im, 'magic_title', .55):
            return 'magic'
        return None

    def sold(self, im, cx, cy):
        return self.hit(im, 'sold', .5, area=(cx - 45, cy - 30, cx + 45, cy + 30)) is not None

    def popup(self, im):
        cancel = self.hit(im, 'popup_cancel', .55, area=(320, 150, 470, 520))
        buy = self.hit(im, 'popup_buy_word', .55, area=(150, 150, 300, 520))
        if not cancel or not buy or abs(cancel[1] - buy[1]) > 25:
            return None
        return {'cancel': cancel, 'buy': [buy[0], buy[1] + 8]}

    @staticmethod
    def currency(im, buy):
        """Icon left of the price under the popup '구매': 'mana' (blue gem) / 'crystal' (red) / None."""
        x, y = buy
        a = im[y + 2:y + 24, x - 72:x - 16].astype(int)     # the price is centred: the icon moves with its digits
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        blue = int(((b > 190) & (r < 120) & (g > 90)).sum())
        red = int(((r > 190) & (g < 100) & (b > 80) & (b < 190)).sum())
        if blue >= 25 and red < 10:
            return 'mana'
        if red >= 25:
            return 'crystal'
        return None

    def confirm(self, im):
        yes = self.hit(im, 'confirm_yes', .55)
        no = self.hit(im, 'confirm_no', .55)
        if not yes or not no:
            return None
        a = im[185:225, 280:720].astype(int)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        blue = int(((b > 190) & (r < 120) & (g > 90)).sum())
        red = int(((r > 190) & (g < 100) & (b > 80) & (b < 190)).sum())
        return {'yes': yes, 'no': no, 'mana_icon': blue >= 25 and red < 10}


class VillageTaskCycle:
    def __init__(self, worker):
        self.w = worker
        self.options = worker.cfg.get('village_tasks', {})
        self.task = worker.store.flag(worker.id, 'village_tasks') or {}
        self.vision = None
        self.last_input = -1e9
        self.last_input_mono = 0.0
        self.next_scan = 0.0
        self.ocr_jobs = {}
        if self.task.get('enabled'):        # a run cut by a restart is not resumed blindly
            self.task.update(enabled=False, phase='complete', note='restart')
            self.save()

    @property
    def active(self):
        return bool(self.task.get('enabled'))

    def save(self):
        self.w.store.flag(self.w.id, 'village_tasks', self.task)

    def log(self, text, *args):
        LOG.info('%s village ' + text, self.w.id, *args)

    # -- helpers -----------------------------------------------------------
    def tap(self, label, point, check, now, gap=1.2):
        w = self.w
        if now - self.last_input < gap:
            return False
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():
            return False
        image = w.device.capture()
        if not check(image):
            return False
        try:
            w.device.tap([round(v * image.size[i] / SIZE[i]) for i, v in enumerate(point)])
        except Exception as exc:
            self.log('tap %s deferred: %s', label, exc)
            return False
        self.last_input = now
        self.last_input_mono = time.monotonic()
        w.expected = None
        self.task['last_action'] = label
        self.save()
        self.log('action=%s %s', label, list(point))
        return True

    def read(self, image, kind, crop):
        """Windows OCR of a crop on a separate thread; None until ready (read after the last tap only)."""
        entry = self.ocr_jobs.get(kind)
        if entry is None:
            if any(not j.done() for j, _ in self.ocr_jobs.values()):
                return None
            self.ocr_jobs[kind] = (OCR_POOL.submit(ocr, crop(image)), time.monotonic())
            return None
        job, submitted = entry
        if not job.done():
            return None
        self.ocr_jobs.pop(kind, None)
        if submitted < self.last_input_mono:
            return None
        return [] if job.exception() else job.result()

    @staticmethod
    def crystal_crop(image):
        n = image.convert('RGB').resize(SIZE, Image.Resampling.LANCZOS)
        b = CRYSTAL_BOX
        return n.crop(b).resize(((b[2] - b[0]) * 4, (b[3] - b[1]) * 4), Image.Resampling.LANCZOS)

    @staticmethod
    def popup_crop(top, bottom):
        def crop(image):
            n = image.convert('RGB')
            sx, sy = n.size[0] / SIZE[0], n.size[1] / SIZE[1]
            box = (int(150 * sx), int(top * sy), int(520 * sx), int(bottom * sy))
            c = n.crop(box)
            if c.size[0] < 900:
                c = c.resize((c.size[0] * 2, c.size[1] * 2), Image.Resampling.LANCZOS)
            return c
        return crop

    @staticmethod
    def confirm_crop(image):
        n = image.convert('RGB')
        sx, sy = n.size[0] / SIZE[0], n.size[1] / SIZE[1]
        c = n.crop((int(270 * sx), int(180 * sy), int(730 * sx), int(230 * sy)))
        return c.resize((c.size[0] * 2, c.size[1] * 2), Image.Resampling.LANCZOS)

    # -- start conditions --------------------------------------------------
    def free(self):
        w = self.w
        if str(getattr(w, 'state', '') or '').startswith('world_arena_'):
            return False
        if (w.remote_ticket or w.activity.active or w.dimension_cycle.active or w.tower_cycle.active
                or w.exploration_cycle.active or w.arena_cycle.phase or w.world_boss.active
                or w.operation or w.store.unresolved(w.id)):
            return False
        if w.mailbox_cycle.task.get('enabled') or w.daily_cycle.task.get('enabled'):
            return False
        world = w.world_cycle
        if world and world.active:
            return False
        return True

    def tick_image(self, image, now):
        w = self.w
        t = self.task
        if not self.options.get('enabled') or w.cfg['mode'] != 'live':
            return False
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():
            return False
        if self.vision is None:
            self.vision = VillageVision(w.rec.path.parent)
        if not t.get('enabled'):
            if now < self.next_scan or not self.free():
                return False
            self.next_scan = now + SCAN_SECONDS
            if w.streak < w.cfg.get('stable_frames', 2):
                return False
            im = VillageVision.norm(image)
            bubbles = self.vision.bubbles(im) if self.options.get('collect', True) else []
            chests = self.vision.chests(im) if self.options.get('shop', True) else []
            ignored = [p for p, until in (t.get('ignored') or []) if until > time.time()]
            chests = [c for c in chests if not any(abs(c[0] - p[0]) < 25 and abs(c[1] - p[1]) < 25 for p in ignored)]
            if not bubbles and not chests:
                return False
            o = w.rec.recognize(image)
            if o.state != 'dungeon_home':
                return False
            self.task = t = {'enabled': True, 'started': time.time(), 'phase': 'village', 'bubbles_done': 0,
                             'chests_done': 0, 'bought': [], 'opened': '', 'crystals': None,
                             'ignored': [[p, u] for p, u in (self.task.get('ignored') or []) if u > time.time()]}
            self.save()
            self.log('start: bubbles %s chests %s', [b['kind'] for b in bubbles], chests)
        if time.time() - t['started'] > self.options.get('timeout', RUN_TIMEOUT):
            return self.give_up(image, now)
        im = VillageVision.norm(image)
        c = self.vision.confirm(im)
        if c:
            return self.on_confirm(image, im, c, now)
        p = self.vision.popup(im)
        if p:
            return self.on_popup(image, im, p, now)
        kind = self.vision.shop(im)
        if kind:
            return self.on_shop(image, im, kind, now)
        if t['phase'] == 'opening' and now - self.last_input > 5 and self.vision.hit(im, 'shop_close', .55):
            # '구매' opened a window that is not the magic / guild magic shop: close it, leave that building alone.
            if self.tap('foreign_close', SHOP_CLOSE, lambda f: self.vision.shop(VillageVision.norm(f)) is None, now):
                self.ignore(t.get('chest'))
                t['phase'] = 'village'
                self.save()
                self.log('chest building opened an unknown window: closed, ignored for 1 h')
            return True
        if t['phase'] == 'menu':
            # 2026-12-17 10:09 다에: with a building selected the bottom menu reads 구매/정보/편집, which the recognizer
            # does not call 'dungeon_home'; the menu was never handled, the run ended on 'unknown screen' and the
            # account paused (unknown_screen_persisted) with the shop building still selected.
            return self.on_village(image, im, None, now)
        o = w.rec.recognize(image)
        if o.state == 'dungeon_home':
            return self.on_village(image, im, o, now)
        if now - self.last_input > 8 and o.state not in {'unknown', 'loading'}:
            self.finish('other screen ' + o.state)
            return False
        if now - self.last_input > 20:
            self.finish('unknown screen')
            return False
        return True

    # -- village -----------------------------------------------------------
    def on_village(self, image, im, o, now):
        t = self.task
        v = self.vision
        if now - self.last_input < 1.5:
            return True
        if t['phase'] == 'menu':
            # A chest building was tapped: its menu must offer '구매'.
            buy = v.menu_buy(im)
            if buy:
                check = lambda fresh: v.menu_buy(VillageVision.norm(fresh)) is not None
                if self.tap('shop_open', MENU_BUY, check, now):
                    t['phase'] = 'opening'
                    self.save()
                return True
            if now - self.last_input > 4:
                self.ignore(t.get('chest'))
                t['phase'] = 'village'
                self.save()
                self.log('chest building without 구매 menu: ignored for 1 h')
            return True
        if t['phase'] == 'opening' and now - self.last_input < 6:
            return True
        if t['phase'] == 'opening':
            self.ignore(t.get('chest'))
            t['phase'] = 'village'
            self.save()
        bubbles = v.bubbles(im) if self.options.get('collect', True) else []
        if bubbles and t['bubbles_done'] < MAX_BUBBLES:
            b = bubbles[0]
            check = lambda fresh: any(abs(x['point'][0] - b['point'][0]) <= 6 and abs(x['point'][1] - b['point'][1]) <= 6
                                      for x in v.bubbles(VillageVision.norm(fresh)))
            if self.tap('collect_' + b['kind'], b['point'], check, now):
                t['bubbles_done'] += 1
                self.save()
            return True
        chests = [c for c in v.chests(im) if not self.is_ignored(c)] if self.options.get('shop', True) else []
        if chests and t['chests_done'] < MAX_CHESTS:
            if t.get('crystals') is None:
                lines = self.read(image, 'crystals', self.crystal_crop)
                if lines is None:
                    return True
                # '1,026' may come back split ('1,' / '026'): the HUD box holds one number only.
                joined = number(''.join(l['text'] for l in lines))
                values = [joined] if joined is not None and joined < 1_000_000 else []
                if len(values) != 1:
                    t['crystal_unread'] = t.get('crystal_unread', 0) + 1
                    self.log('crystal count unread (%s): %r', t['crystal_unread'], [l['text'] for l in lines])
                    self.save()
                    if t['crystal_unread'] >= 3:
                        self.finish('crystals unread: shop skipped')
                    return True
                t['crystals'] = values[0]
                self.save()
                self.log('crystals before shop: %s', values[0])
            chest = chests[0]
            check = lambda fresh: any(abs(x[0] - chest[0]) <= 8 and abs(x[1] - chest[1]) <= 8
                                      for x in v.chests(VillageVision.norm(fresh)))
            if self.tap('shop_chest', chest, check, now):
                t.update(phase='menu', chest=chest)
                t['chests_done'] += 1
                self.save()
            return True
        # Nothing left: the crystal count must not have dropped.
        if t.get('crystals') is not None and not t.get('checked_after'):
            lines = self.read(image, 'crystals', self.crystal_crop)
            if lines is None:
                if now - self.last_input > 30:
                    self.finish('done (crystals after unread)')
                return True
            values = [number(l['text']) for l in lines if number(l['text']) is not None]
            if len(values) != 1:
                t['after_unread'] = t.get('after_unread', 0) + 1
                self.save()
                if t['after_unread'] >= 3:
                    self.finish('done (crystals after unread)')
                return True
            t['checked_after'] = True
            self.save()
            if values[0] < t['crystals']:
                LOG.error('%s village: crystals dropped %s -> %s during the shop run', self.w.id, t['crystals'], values[0])
                self.finish('crystals dropped')
                self.w.pause('village_shop_crystal_changed')
                return True
            self.log('crystals after: %s', values[0])
        self.finish('done')
        return True

    def ignore(self, point):
        if point:
            self.task.setdefault('ignored', []).append([point, time.time() + 3600])

    def is_ignored(self, c):
        return any(abs(c[0] - p[0]) < 25 and abs(c[1] - p[1]) < 25 and until > time.time()
                   for p, until in (self.task.get('ignored') or []))

    # -- shop window -------------------------------------------------------
    def on_shop(self, image, im, kind, now):
        t = self.task
        v = self.vision
        if t['phase'] not in {'opening', 'shop', 'buying'}:
            return False                    # a shop someone else opened
        if t['phase'] == 'opening':
            t.update(phase='shop', opened=kind, cells={}, shop=kind)
            self.save()
            self.log('%s shop open', kind)
        if t['phase'] == 'buying':
            cell = t.get('cell') or {'key': '?', 'xy': [0, 0], 'name': '?'}
            if cell['key'] != '?' and v.sold(im, *cell['xy']):
                t['bought'].append(cell['name'])
                self.log('bought %s (%s, %s mana)', cell['name'], kind, cell.get('price'))
                t['cells'][cell['key']] = 'bought'
            elif now - self.last_input < 4:
                return True
            else:
                t['cells'][cell['key']] = 'buy_unconfirmed'
            t['phase'] = 'shop'
            self.save()
        if now - self.last_input < 1.2:
            return True
        close = lambda fresh: self.vision.shop(VillageVision.norm(fresh)) == kind
        if t.get('stop_buying'):
            if self.tap('shop_close', SHOP_CLOSE, close, now):
                t.update(phase='village', opened='')
                self.save()
            return True
        for cy in ROWS[kind]:
            for cx in COLS:
                key = '%d,%d' % (cx, cy)
                if key in t['cells']:
                    continue
                if v.sold(im, cx, cy):
                    t['cells'][key] = 'sold'
                    continue
                stars = v.cell_stars(im, cx, cy)
                if stars is not None and (stars == -1 or 1 <= stars <= 5):
                    t['cells'][key] = 'skip %s stars' % stars
                    continue
                if self.tap('shop_cell', [cx, cy], close, now):
                    t['cell'] = {'key': key, 'xy': [cx, cy], 'stars': stars}
                    t['cells'][key] = 'opened'
                    self.save()
                return True
        if self.tap('shop_close', SHOP_CLOSE, close, now):
            t.update(phase='village', opened='')
            self.save()
            self.log('%s shop checked: %s', kind, t['cells'])
        return True

    def on_popup(self, image, im, p, now):
        t = self.task
        v = self.vision
        if t['phase'] not in {'shop', 'buying'} or not t.get('cell'):
            return False
        cell = t['cell']
        same = lambda fresh: v.popup(VillageVision.norm(fresh)) is not None
        if t['phase'] == 'buying':
            # The confirmation did not come (or '아니오' brought us back): leave the item.
            if now - self.last_input > 4 and self.tap('popup_cancel', p['cancel'], same, now):
                t['phase'] = 'shop'
                t['cells'][cell['key']] = 'buy_unconfirmed'
                self.save()
            return True
        if now - self.last_input < 1.0:
            return True
        lines = self.read(image, 'popup', self.popup_crop(60, p['buy'][1] - 30))
        if lines is None:
            return True
        buy, reason = decide(lines, cell.get('stars'))
        cell['name'] = reason
        if buy and t.get('crystals') is None:
            buy, reason = False, 'crystals unread'
        if buy and self.options.get('buy', True) is False:
            buy, reason = False, 'buy disabled: ' + reason
        currency = v.currency(im, p['buy'])
        if buy and currency != 'mana':
            buy, reason = False, 'price currency %s: %s' % (currency, reason)
        self.log('cell %s (%s stars): %s -> %s', cell['key'], cell.get('stars'), reason, 'BUY' if buy else 'skip')
        if not buy:
            if self.tap('popup_cancel', p['cancel'], same, now):
                t['cells'][cell['key']] = 'skip: ' + reason
                self.save()
            return True
        check = lambda fresh: (lambda q: q is not None and v.currency(VillageVision.norm(fresh), q['buy']) == 'mana')(
            v.popup(VillageVision.norm(fresh)))
        if self.tap('popup_buy', p['buy'], check, now):
            t['phase'] = 'buying'
            t['cells'][cell['key']] = 'buying'
            self.save()
        return True

    def on_confirm(self, image, im, c, now):
        t = self.task
        v = self.vision
        if t['phase'] != 'buying' or not t.get('cell') or t.get('confirm_sent') == t['cell']['key']:
            if t['phase'] in {'shop', 'buying'} and now - self.last_input > 3:
                same = lambda fresh: v.confirm(VillageVision.norm(fresh)) is not None
                self.tap('confirm_no', c['no'], same, now)
            return t['phase'] in {'shop', 'buying'}
        if now - self.last_input < 1.0:
            return True
        lines = self.read(image, 'confirm', self.confirm_crop)
        if lines is None:
            return True
        text = squash(''.join(l['text'] for l in lines))
        same = lambda fresh: v.confirm(VillageVision.norm(fresh)) is not None
        ok = ('구입' in text and '크리스탈' not in text and c['mana_icon'])
        if not ok:
            self.log('confirmation refused: %r mana_icon=%s', text, c['mana_icon'])
            if self.tap('confirm_no', c['no'], same, now):
                t['cells'][t['cell']['key']] = 'confirm refused'
                t['phase'] = 'shop'
                self.save()
            return True
        t['cell']['price'] = number(text.split('에')[0])
        check = lambda fresh: (lambda q: q is not None and q['mana_icon'])(v.confirm(VillageVision.norm(fresh)))
        if self.tap('confirm_yes', c['yes'], check, now):
            t['confirm_sent'] = t['cell']['key']
            self.save()
        return True

    # -- end ---------------------------------------------------------------
    def finish(self, note):
        t = self.task
        t.update(enabled=False, finished=time.time(), phase='complete', note=note)
        self.save()
        self.w.expected = None
        self.log('done: %s (bubbles %s, chests %s, bought %s)', note, t.get('bubbles_done'), t.get('chests_done'),
                 t.get('bought'))
        self.next_scan = time.monotonic() + (300 if note != 'done' else SCAN_SECONDS)

    def give_up(self, image, now):
        im = VillageVision.norm(image)
        v = self.vision
        c = v.confirm(im)
        if c and self.task.get('phase') in {'shop', 'buying'}:
            self.tap('confirm_no', c['no'], lambda f: True, now)
            return True
        p = v.popup(im)
        if p and self.task.get('phase') in {'shop', 'buying'}:
            self.tap('popup_cancel', p['cancel'], lambda f: True, now)
            return True
        if v.shop(im) and self.task.get('opened'):
            if self.tap('shop_close', SHOP_CLOSE, lambda f: True, now):
                self.task['opened'] = ''
                self.save()
            return True
        self.finish('timeout')
        return False
