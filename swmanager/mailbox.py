"""Mailbox energy and heart (social point) energy purchase, all accounts.

User 2026-11-21 16:15: "우편함에 있는 번개들 모두받기 기능이 있거든? 일반 길드는 모두받기하면되고
하트는 모두받기 후에. 하트가 1000개이상이면 갯수만큼 게이지 드래그해서 노란번개사도록 조치해줘요.
세개계정 모두 메인화면의 로직으로요"

Flow (once per hour, only from the idle village main screen):
  mailbox -> 우편함/길드 우편함 '에너지 받기' (only when an energy item is listed; the
  days gauge is moved to its end so every energy item is received) -> 소셜포인트 '모두 받기'
  -> close -> when hearts >= 1000: village 'charge' -> shop card 1 '에너지 충전 +20 ♥500'
  -> quantity gauge set to floor(hearts/500) (max 6) with +/- and verified by OCR
  ('♥N에 구입', not red) -> one '구매' tap -> hearts must drop by the price -> close.

Crystals are never spent: only the heart card (heart icon + 500) is tapped; the
neighbouring cards cost crystals (30/60/90). The quantity gauge maximum does not depend
on owned hearts (6 = ♥3000 shown in red when short), so it is never dragged to the end.
A crystal count that changes during the purchase pauses the account.
"""
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from PIL import Image

LOG = logging.getLogger('swmanager')
SIZE = (1000, 562)
OCR_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mailbox-ocr')
HEART_PRICE = 500
QTY_MAX = 6
HEARTS_UNREAD_LIMIT = 3   # shop reads (~2 s apart) without a hearts number -> close, no purchase (2026-12-06)
TABS = ('general', 'guild', 'social')
TAB_XY = {'general': (234, 56), 'guild': (420, 56), 'social': (604, 56)}
TAB_BOX = {'general': (130, 30, 300, 80), 'guild': (312, 30, 487, 80), 'social': (497, 30, 670, 80)}
SLIDER = ((401, 191), (612, 191))      # energy days gauge: handle -> right end
MAIL_ICON = (57, 151)
CHARGE_XY = (755, 508)
SHOP_CARD = (169, 271)
SHOP_CLOSE = (968, 58)
MAIL_CLOSE = (904, 86)


def hour_slot(timezone='Asia/Seoul'):
    return datetime.now(ZoneInfo(timezone)).strftime('%Y-%m-%dT%H')


def ocr(image):
    from .daily_missions import ocr_lines
    return ocr_lines(image)


def number(text):
    digits = re.sub(r'[^0-9]', '', text or '')
    return int(digits) if digits else None


SHEET_ROW = 160   # y split of the shop OCR sheet (hearts row above, crystals row below)
OCR_BOXES = {'hearts': (495, 445, 610, 478), 'crystals': (820, 445, 945, 478), 'price': (340, 312, 660, 352)}


def ocr_sheet(image, kind):
    """Windows OCR misses small numbers on the full frame (2026-11-17 shop: 360/898);
    4x crops read them. 'shop' stacks hearts over crystals, 'qty' is the price line."""
    n = image.convert('RGB').resize(SIZE, Image.Resampling.LANCZOS)
    def crop(name, scale):
        b = OCR_BOXES[name]
        return n.crop(b).resize(((b[2] - b[0]) * scale, (b[3] - b[1]) * scale), Image.Resampling.LANCZOS)
    if kind == 'qty':
        return crop('price', 3)
    hearts, crystals = crop('hearts', 4), crop('crystals', 4)
    sheet = Image.new('RGB', (max(hearts.width, crystals.width), SHEET_ROW * 2), (40, 30, 20))
    sheet.paste(hearts, (0, 10))
    sheet.paste(crystals, (0, SHEET_ROW + 10))
    return sheet


class MailVision:
    TEXT = {'home_mail_label', 'mail_close', 'mail_tab_general', 'mail_tab_guild', 'mail_tab_social', 'btn_energy',
            'btn_all_mail', 'btn_all_social', 'edialog_title', 'edialog_days', 'edialog_receive', 'edialog_cancel',
            'home_charge', 'shop_title', 'shop_heart_price', 'shop_crystal_price30', 'qty_title', 'qty_buy',
            'qty_close', 'qty_plus', 'qty_minus', 'social_full_text', 'social_full_ok'}

    def __init__(self, directory):
        import json
        root = Path(directory) / 'templates' / 'mailbox'
        self.boxes = {k: v['box'] for k, v in json.loads((root / 'boxes.json').read_text(encoding='utf8')).items()}
        self.templates = {k: np.asarray(Image.open(root / (k + '.png')).convert('RGB')) for k in self.boxes}
        self.edges = {k: cv2.Canny(t, 60, 150) for k, t in self.templates.items()}

    @staticmethod
    def norm(image):
        return np.asarray(image.convert('RGB').resize(SIZE, Image.Resampling.LANCZOS))

    def score(self, im, name, margin=10):
        """Best match of a template near its recorded box -> (score, centre)."""
        x1, y1, x2, y2 = self.boxes[name]
        a = im[max(0, y1 - margin):y2 + margin, max(0, x1 - margin):x2 + margin]
        t = self.templates[name]
        if a.shape[0] < t.shape[0] or a.shape[1] < t.shape[1]:
            return 0.0, None
        if name in self.TEXT:
            e = cv2.Canny(a, 60, 150)
            if np.count_nonzero(self.edges[name]) < 15:
                return 0.0, None
            _, s, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(e, self.edges[name], cv2.TM_CCOEFF_NORMED))
        else:
            r = cv2.matchTemplate(a.astype(np.float32), t.astype(np.float32), cv2.TM_SQDIFF)
            _, _, (x, y), _ = cv2.minMaxLoc(r)
            s = 1 - float(np.mean(np.abs(a[y:y + t.shape[0], x:x + t.shape[1]].astype(np.float32) - t))) / 255
        return float(s), [max(0, x1 - margin) + x + t.shape[1] // 2, max(0, y1 - margin) + y + t.shape[0] // 2]

    def hit(self, im, name, minimum):
        s, p = self.score(im, name)
        return p if s >= minimum else None

    def items(self, im, name, minimum=.90):
        """Rows in the mailbox list showing the energy / heart reward icon."""
        t = self.templates[name].astype(np.float32)
        col = im[150:540, 585:650].astype(np.float32)
        r = cv2.matchTemplate(col, t, cv2.TM_SQDIFF)
        rows = []
        for _ in range(6):
            _, _, (x, y), _ = cv2.minMaxLoc(r)
            s = 1 - float(np.mean(np.abs(col[y:y + t.shape[0], x:x + t.shape[1]] - t))) / 255
            if s < minimum:
                break
            rows.append([585 + x + t.shape[1] // 2, 150 + y + t.shape[0] // 2])
            r[max(0, y - 30):y + 30, :] = np.inf
        return rows

    def screen(self, image):
        im = self.norm(image)
        # 2026-12-14 15:20/15:50 희옥: '모두 받기' on the social tab when hearts are at the cap opens
        # '소셜 포인트 최대 보유량에 도달하여 더 이상 진행할 수 없습니다. [확인]' over the mailbox. The cycle tapped the
        # mailbox X through it, the screen stayed unknown and the account paused twice (unknown_screen_persisted).
        ok = self.hit(im, 'social_full_ok', .55)
        if ok and self.hit(im, 'social_full_text', .55):
            return {'state': 'mail_social_full', 'ok': ok}
        if self.hit(im, 'qty_title', .55) and self.hit(im, 'qty_buy', .55) and self.hit(im, 'qty_close', .55):
            heart = self.score(im, 'qty_heart')
            return {'state': 'mail_qty', 'heart_icon': heart[0] >= .88, 'heart_xy': heart[1],
                    'buy': self.hit(im, 'qty_buy', .55), 'close': self.hit(im, 'qty_close', .55),
                    'plus': self.hit(im, 'qty_plus', .5), 'minus': self.hit(im, 'qty_minus', .5)}
        if self.hit(im, 'edialog_title', .55) and self.hit(im, 'edialog_days', .55):
            receive = self.hit(im, 'edialog_receive', .55)
            if receive and self.hit(im, 'edialog_cancel', .55):
                return {'state': 'mail_energy_dialog', 'receive': receive}
        if self.hit(im, 'shop_title', .55):
            heart = self.score(im, 'shop_heart_price')
            crystal = self.score(im, 'shop_crystal_price30')
            if heart[0] >= .55 and crystal[0] >= .45:
                return {'state': 'mail_shop', 'heart_card': heart[0] >= .6}
        if (self.hit(im, 'mail_close', .55) and self.hit(im, 'mail_tab_general', .5)
                and self.hit(im, 'mail_tab_social', .5)):
            light = {k: float(im[b[1]:b[3], b[0]:b[2]].mean()) for k, b in TAB_BOX.items()}
            tab = max(light, key=light.get)
            ordered = sorted(light.values())
            if ordered[-1] - ordered[-2] < 12:
                return {}
            f = {'state': 'mail_box', 'tab': tab}
            if tab == 'social':
                f.update(button=self.hit(im, 'btn_all_social', .55), items=self.items(im, 'item_heart'))
            else:
                f.update(button=self.hit(im, 'btn_energy', .55), items=self.items(im, 'item_energy'))
            return f
        return {}

    def home(self, image):
        im = self.norm(image)
        return {'mail': self.hit(im, 'home_mail_label', .55), 'charge': self.hit(im, 'home_charge', .55)}


class MailboxCycle:
    def __init__(self, worker):
        self.w = worker
        self.options = worker.cfg.get('mailbox', {})
        self.task = worker.store.flag(worker.id, 'mailbox') or {}
        self.vision = None
        self.last_input = -1e9
        self.ocr_jobs = {}

    def save(self):
        self.w.store.flag(self.w.id, 'mailbox', self.task)

    def log(self, text, *args):
        LOG.info('%s mailbox ' + text, self.w.id, *args)

    def finish(self, note):
        self.task.update(enabled=False, last_slot=self.task.get('slot'), finished=time.time(), phase='complete', note=note)
        self.save()
        self.w.expected = None
        self.log('done: %s', note)

    # -- input -------------------------------------------------------------
    def fresh(self, check):
        """A new capture whose recognition still agrees; None when it does not."""
        image = self.w.device.capture()
        return image if check(image) else None

    def tap(self, label, point, check, now, gap=1.2):
        w = self.w
        if now - self.last_input < gap:
            return False
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():
            return False
        image = self.fresh(check)
        if image is None:
            return False
        try:
            w.device.tap([round(v * image.size[i] / SIZE[i]) for i, v in enumerate(point)])
        except Exception as exc:   # windows_frame_expired etc.: retry on a later frame
            self.log('tap %s deferred: %s', label, exc)
            return False
        self.last_input = now
        self.last_input_mono = time.monotonic()
        w.expected = None
        self.task['last_action'] = label
        self.own(label)
        self.save()
        self.log('action=%s', label)
        return True

    OPENS = {'open_mailbox': 'mailbox', 'open_charge_shop': 'shop', 'open_heart_energy': 'qty'}
    CLOSES = {'close_mailbox': 'mailbox', 'close_shop': 'shop', 'close_quantity': 'qty', 'heart_buy': 'qty'}

    def own(self, label):
        """2026-11-21 20:39 account3: the cycle closed a shop and a quantity window that
        someone else had opened. Only windows the cycle opened itself are touched."""
        opened = set(self.task.get('opened', []))
        if label in self.OPENS:
            opened.add(self.OPENS[label])
        if label in self.CLOSES:
            opened.discard(self.CLOSES[label])
        self.task['opened'] = sorted(opened)

    def heart_purchase_ok(self):
        """2026-12-10 23:1x user rule: no purchase outside exploration (crystal_policy.heart_purchase_ok)."""
        from .crystal_policy import heart_purchase_ok
        return heart_purchase_ok(self.w.cfg) and self.options.get('heart_purchase', True) is not False

    def owns(self, state):
        need = {'mail_box': 'mailbox', 'mail_energy_dialog': 'mailbox', 'mail_social_full': 'mailbox',
                'mail_shop': 'shop', 'mail_qty': 'qty'}[state]
        if state == 'mail_social_full' and self.task.get('last_action') in {'receive_hearts', 'close_mailbox'}:
            return True     # the X may have gone through the notice before it showed: still our mailbox
        return need in self.task.get('opened', [])

    def drag(self, label, start, end, check, now):
        w = self.w
        if now - self.last_input < 1.2:
            return False
        image = self.fresh(check)
        if image is None:
            return False
        sx = [round(v * image.size[i] / SIZE[i]) for i, v in enumerate(start)]
        ex = [round(v * image.size[i] / SIZE[i]) for i, v in enumerate(end)]
        try:
            w.device.drag(sx, ex, duration_ms=450)
        except Exception as exc:
            self.log('drag %s deferred: %s', label, exc)
            return False
        self.last_input = now
        self.last_input_mono = time.monotonic()
        self.log('action=%s', label)
        return True

    def read(self, image, key, kind):
        """Windows OCR of enlarged number areas on a separate thread; None until ready.

        2026-12-10 22:52 account3 (user: "희옥계정 왜 멈췄니"): jobs were keyed by the second ('qty-%d' % now) and a
        result was only taken within that same second. One OCR now takes ~2 s (PowerShell start), so every
        finished job belonged to an older key and was never read: a new OCR every 2 s, no '구매' for the whole
        5-minute timeout. One job per kind now; its result is used when it was read after the last tap
        (an older reading may show the price before a +/- tap). `key` is kept for callers and logs only."""
        entry = self.ocr_jobs.get(kind)
        if entry is None:
            if any(not j.done() for j, _ in self.ocr_jobs.values()):
                return None
            self.ocr_jobs[kind] = (OCR_POOL.submit(ocr, ocr_sheet(image, kind)), time.monotonic())
            return None
        job, submitted = entry
        if not job.done():
            return None
        self.ocr_jobs.pop(kind, None)
        if submitted < getattr(self, 'last_input_mono', 0.0):
            return None              # read before the last tap: read the screen again
        return [] if job.exception() else job.result()

    # -- reading -----------------------------------------------------------
    @staticmethod
    def shop_counts(lines):
        """OCR sheet rows: hearts above, crystals below (see ocr_sheet)."""
        rows = sorted(lines, key=lambda l: l['words'][0]['y'])
        top = [number(l['text']) for l in rows if l['words'][0]['y'] < SHEET_ROW]
        bottom = [number(l['text']) for l in rows if l['words'][0]['y'] >= SHEET_ROW]
        return (top[0] if len(top) == 1 else None), (bottom[0] if len(bottom) == 1 else None)

    @staticmethod
    def qty_price(lines):
        for line in lines:
            m = re.search(r'([0-9][0-9,]*)\s*에\s*구', line['text'])
            if m:
                return int(m.group(1).replace(',', ''))
        return None

    @staticmethod
    def price_red(im):
        """The amount turns red when hearts are short."""
        a = im[320:348, 388:445].astype(int)   # digits only (the heart icon is red too)
        red = (a[..., 0] > 180) & (a[..., 1] < 110) & (a[..., 2] < 110)
        return int(red.sum()) > 30

    # -- main --------------------------------------------------------------
    def can_start(self, o):
        w = self.w
        if o.state != 'dungeon_home' or w.streak < w.cfg.get('stable_frames', 2):
            return False
        return self.free()

    def free(self):
        """The non-image part of can_start (design 41 12-10: checked before the 0.23 s full-screen read)."""
        w = self.w
        if str(getattr(w, 'state', '') or '').startswith('world_arena_'):
            return False
        if (w.remote_ticket or w.activity.active or w.dimension_cycle.active or w.tower_cycle.active
                or w.exploration_cycle.active or w.arena_cycle.phase or w.world_boss.active
                or w.operation or w.store.unresolved(w.id)):
            return False
        world = w.world_cycle
        if world and world.active:
            return False
        village = getattr(w, 'village_cycle', None)       # design 44: a shop run owns the village
        if village is not None and village.active:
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
            self.vision = MailVision(w.rec.path.parent)
        slot = hour_slot(self.options.get('timezone', 'Asia/Seoul'))
        if not t.get('enabled') and self.leftover(image, now):
            return True
        if not t.get('enabled'):
            if t.get('last_slot') == slot:
                return False
            # 2026-12-10 design 41: during a World Arena batch this read (0.23 s) ran on every frame until the hour's
            # mailbox could start, so World Arena frames were 0.3 s old at its decision. Cheap conditions first.
            if not self.free():
                return False
            o = w.rec.recognize(image)
            if not self.can_start(o) or not self.vision.home(image).get('mail'):
                return False
            self.task = t = {'enabled': True, 'slot': slot, 'started': time.time(), 'phase': 'mail',
                             'done': [], 'purchases': 0}
            self.save()
            self.log('start (slot %s)', slot)
        if time.time() - t['started'] > self.options.get('timeout', 300):
            return self.give_up(image, now)
        f = self.vision.screen(image)
        state = f.get('state')
        if state:
            w.state = state
            w.observed_activity = {'state': state, 'facts': {k: v for k, v in f.items() if k != 'state'},
                                   'updated': time.time()}
        if state and not self.owns(state):
            if state == 'mail_qty' and t.get('phase') == 'bought' and now - self.last_input < 8:
                # 2026-12-07 14:03 account2: the quantity dialog we just bought from is still fading out (heart_buy
                # closes 'qty'); it is ours, not someone else's window. Wait for the purchase popup / shop.
                return True
            return False     # someone else's mailbox/shop window: leave it alone
        if state == 'mail_social_full':
            return self.social_full(f, now)
        if state == 'mail_energy_dialog':
            return self.energy_dialog(f, now)
        if state == 'mail_box':
            return self.mailbox(f, now)
        if state == 'mail_shop':
            return self.shop(image, f, now)
        if state == 'mail_qty':
            return self.quantity(image, f, now)
        o = w.rec.recognize(image)
        if o.state == 'dungeon_home':
            return self.home(image, o, now)
        if t.get('phase') == 'bought' and now - self.last_input < 8:
            return True     # reward / result overlay after the purchase settles back to the shop
        if now - self.last_input > 6 and o.state not in {'unknown', 'loading'}:
            # Another screen took over (promotion, notice ...): let normal handling run.
            return False
        return True

    def home(self, image, o, now):
        t = self.task
        h = self.vision.home(image)
        check = self.home_check
        if t['phase'] == 'mail':
            if h.get('mail'):
                self.tap('open_mailbox', MAIL_ICON, check, now)
            return True
        if t['phase'] == 'shop':
            if o.facts.get('menu') == 'repeat' and h.get('charge'):
                self.tap('open_charge_shop', CHARGE_XY, check, now)
            elif o.facts.get('facility_button'):
                self.tap('select_battle_facility', o.facts['facility_button'], check, now)
            return True
        self.finish(t.get('note') or 'complete')
        return True

    def home_check(self, image):
        """Cheap village check before a tap. 2026-11-21 21:00 account1: a full recognition
        here outlasted the input frame (windows_frame_expired for 5 minutes)."""
        if self.vision.screen(image) or not self.vision.home(image).get('mail'):
            return False
        nav = getattr(self.w.rec, 'navigation', None)
        return not (nav and nav.facts(image, promotion_only=True))

    def mailbox(self, f, now):
        t = self.task
        tab = f['tab']
        same = lambda im: (self.vision.screen(im).get('tab') == tab)
        if t['phase'] != 'mail':
            self.tap('close_mailbox', MAIL_CLOSE, same, now)
            return True
        if tab not in t['done']:
            if f['items'] and f['button'] and not t.get('sent_' + tab):
                if self.tap('receive_' + ('hearts' if tab == 'social' else 'energy_' + tab), f['button'], same, now):
                    t['sent_' + tab] = True
                    if tab == 'social':
                        t['done'].append(tab)
                    self.save()
                return True
            if not f['items'] or t.get('sent_' + tab) and tab != 'social' and now - self.last_input > 2.5:
                t['done'].append(tab)
                self.save()
            return True
        nxt = next((x for x in TABS if x not in t['done']), None)
        if nxt:
            self.tap('tab_' + nxt, TAB_XY[nxt], same, now)
            return True
        # All tabs handled: hearts are read in the shop.
        if now - self.last_input < 1.5:
            return True
        if self.tap('close_mailbox', MAIL_CLOSE, same, now):
            t['phase'] = 'shop' if self.heart_purchase_ok() else 'return'
            self.save()
        return True

    def social_full(self, f, now):
        """Hearts at the cap (2026-12-14 희옥): confirm the notice; the social tab counts as done and the mailbox
        closes normally. Hearts are not bought outside exploration (12-10 rule), so the cap is reached by every
        account sooner or later."""
        t = self.task
        check = lambda im: self.vision.screen(im).get('state') == 'mail_social_full'
        if self.tap('social_full_ok', f['ok'], check, now):
            if 'social' not in t['done']:
                t['done'].append('social')
            t['social_full'] = True
            t['opened'] = sorted(set(t.get('opened', [])) | {'mailbox'})   # the mailbox behind it is ours to close
            self.save()
        return True

    def energy_dialog(self, f, now):
        t = self.task
        check = lambda im: self.vision.screen(im).get('state') == 'mail_energy_dialog'
        if not t.get('gauge_max'):
            # Every energy item: move the remaining-days gauge to its end first.
            if self.drag('energy_days_max', SLIDER[0], SLIDER[1], check, now):
                t['gauge_max'] = True
                self.save()
            return True
        if self.tap('energy_receive', f['receive'], check, now):
            t.pop('gauge_max', None)
            self.save()
        return True

    def shop(self, image, f, now):
        t = self.task
        check = lambda im: self.vision.screen(im).get('state') == 'mail_shop'
        if t['phase'] not in {'shop', 'bought'} or (t['phase'] == 'shop' and not self.heart_purchase_ok()):
            if self.tap('close_shop', SHOP_CLOSE, check, now) and t['phase'] == 'shop':
                t['phase'] = 'return'
                t['note'] = 'heart purchase off (user rule 12-10)'
                self.save()
            return True
        lines = self.read(image, 'shop-%d' % int(now // 2), 'shop')
        if lines is None:
            return True
        hearts, crystals = self.shop_counts(lines)
        if hearts is None:
            # 2026-12-06 18:00 account2 (hearts 0): Windows OCR misses a lone '0', so the cycle waited
            # for the 5-minute timeout every hour. The shop is certain (crystals read), the hearts are
            # not readable: close without buying (a purchase still needs hearts read >= the threshold).
            if t['phase'] == 'shop' and crystals is not None:
                t['hearts_unread'] = t.get('hearts_unread', 0) + 1
                self.save()
                if t['hearts_unread'] >= HEARTS_UNREAD_LIMIT and self.tap('close_shop', SHOP_CLOSE, check, now):
                    t['phase'] = 'return'
                    t['note'] = 'hearts unread (no purchase)'
                    self.save()
            return True
        t.pop('hearts_unread', None)
        if t['phase'] == 'bought':
            expect = t['expect_hearts']
            if hearts > expect + HEART_PRICE - 1:
                if now - self.last_input < 6:
                    return True
                self.w.pause('mailbox_heart_purchase_unverified')
                return True
            if crystals is not None and t.get('crystals') is not None and crystals != t['crystals']:
                LOG.error('%s mailbox: crystals changed %s -> %s during the heart purchase', self.w.id, t['crystals'], crystals)
                self.w.pause('mailbox_crystal_changed')
                return True
            t['purchases'] += 1
            self.log('heart purchase confirmed: hearts %s (energy +%s)', hearts, t['bought_energy'])
            t['phase'] = 'shop'
            self.save()
        threshold = self.options.get('heart_threshold', 1000)
        if hearts < threshold or t['purchases'] >= self.options.get('max_purchases', 5):
            if self.tap('close_shop', SHOP_CLOSE, check, now):
                t['phase'] = 'return'
                t['note'] = 'hearts %s' % hearts
                self.save()
            return True
        if not f.get('heart_card'):
            return True
        t['hearts'] = hearts
        t['crystals'] = crystals
        t['want'] = min(hearts // HEART_PRICE, QTY_MAX)
        self.save()
        self.tap('open_heart_energy', SHOP_CARD, check, now)
        return True

    def quantity(self, image, f, now):
        t = self.task
        check = lambda im: self.vision.screen(im).get('state') == 'mail_qty'
        if t['phase'] != 'shop' or not t.get('want') or not self.heart_purchase_ok():
            self.tap('close_quantity', f['close'], check, now)
            return True
        if not f['heart_icon']:
            # Not the heart item: never buy.
            self.tap('close_quantity', f['close'], check, now)
            return True
        lines = self.read(image, 'qty-%d' % int(now // 1), 'qty')
        if lines is None:
            return True
        price = self.qty_price(lines)
        if price is None or price % HEART_PRICE:
            return True
        count = price // HEART_PRICE
        want = t['want']
        if count < want and f.get('plus'):
            self.tap('quantity_plus', f['plus'], check, now, gap=.8)
            return True
        if count > want and f.get('minus'):
            self.tap('quantity_minus', f['minus'], check, now, gap=.8)
            return True
        if count != want:
            return True
        im = MailVision.norm(image)
        if self.price_red(im) or price > t['hearts']:
            self.tap('close_quantity', f['close'], check, now)
            return True

        def confirm(fresh_image):
            g = self.vision.screen(fresh_image)
            return g.get('state') == 'mail_qty' and g.get('heart_icon') and not self.price_red(MailVision.norm(fresh_image))
        if self.tap('heart_buy', f['buy'], confirm, now):
            t.update(phase='bought', expect_hearts=t['hearts'] - price, bought_energy=20 * count)
            self.save()
            self.log('heart purchase sent: %s x ♥500 = ♥%s', count, price)
        return True

    LEFTOVER_SECONDS = 600

    def leftover(self, image, now):
        """2026-12-14 15:56 희옥: the task ran out of time while the hearts-cap notice was up; give_up pressed '확인'
        and finished, leaving its own mailbox open (the login rule only closes the general tab) -> unknown screen,
        paused. A mailbox the cycle opened and never closed is still closed by it for 10 minutes after the task."""
        t = self.task
        # The notice's '확인' was the last input: the mailbox behind it is certainly still open (15:56 the X had
        # gone out earlier, so 'mailbox' had already left the opened list).
        if 'mailbox' not in (t.get('opened') or []) and t.get('last_action') != 'social_full_ok':
            return False
        if time.time() - (t.get('finished') or 0) > self.LEFTOVER_SECONDS:
            t['opened'] = [x for x in t.get('opened') or [] if x != 'mailbox']
            t['last_action'] = 'leftover_dropped'
            self.save()
            return False
        f = self.vision.screen(image)
        state = f.get('state')
        if state == 'mail_social_full':
            self.tap('social_full_ok', f['ok'], lambda im: self.vision.screen(im).get('state') == state, now)
            return True
        if state == 'mail_box':
            tab = f['tab']
            self.tap('close_mailbox', MAIL_CLOSE, lambda im: self.vision.screen(im).get('tab') == tab, now)
            return True
        if state is None and now - self.last_input > 3:
            t['opened'] = [x for x in t.get('opened') or [] if x != 'mailbox']   # closed (or someone else's now)
            if t.get('last_action') == 'social_full_ok':
                t['last_action'] = 'leftover_dropped'
            self.save()
        return False

    def give_up(self, image, now):
        f = self.vision.screen(image)
        state = f.get('state')
        if state and not self.owns(state):
            state = None
        if state == 'mail_qty':
            self.tap('close_quantity', f['close'], lambda im: True, now)
        elif state == 'mail_social_full':
            self.tap('social_full_ok', f['ok'], lambda im: True, now)
        elif state == 'mail_energy_dialog':
            self.tap('close_energy_dialog', [601, 487], lambda im: True, now)
        elif state == 'mail_shop':
            self.tap('close_shop', SHOP_CLOSE, lambda im: True, now)
        elif state == 'mail_box':
            self.tap('close_mailbox', MAIL_CLOSE, lambda im: True, now)
        else:
            self.finish('timeout')
            return False
        if time.time() - self.task['started'] > self.options.get('timeout', 300) + 60:
            self.finish('timeout')
            return False
        return True
