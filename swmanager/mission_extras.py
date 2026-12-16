"""Daily mission score 100: cheap missions done by the hourly daily-mission cycle (design 44 C).

User 2026-12-16 16:0x: "일일미션을 깨야하는데 모든 미션을 깰 필요는 없고 5개인가 6개를깨면 위에 메인미션이
클리어되게끔만하면되거든? 그거 어떻게 로직 설계해서 매일매일 완료할지 설계해서 구현하도록 해요".

After the cycle has claimed every finished row and milestone, the score 'N/100' is read. Below 100:
  1. 우정 나누기 (친구에게 소셜 포인트 보내기 5회): row 바로가기 -> popup 바로가기 -> friend list -> '모두 보내기' ->
     '확인' -> X. No camera move. With 3000 hearts the game first asks '소셜 포인트 최대 보유량에 도달하여 …
     계속 진행하시겠습니까?': '예' (the send still counts; nothing is bought - 12-16 22:0x 희옥 stuck 8 min there).
  2. 소환사의 본분 (몬스터 소환 3회): row 바로가기 -> popup 바로가기 -> summon circle -> the '미지의 소환서' row
     (OCR; never any other scroll: 다에 has 바람의/신비의 소환서 in the same list) -> '소환 ◆300'(mana) as many
     times as the row still needs -> 확인 -> X. The game moved the camera to the summon circle in another field
     (옥절 two fields down, 다에 far left), so the account's recorded drags bring the village back until the
     battle facility is recognised again; otherwise the account pauses (daily_summon_return_unverified).
  Not done: 룬 1회 강화 (12-16: every inventory rune of 옥절/다에 was +15, '최대 강화된 룬입니다'; equipped runes are the
  user's), scenario / water dungeon (energy), guild missions (user plays the guild by hand).
Each step is tried at most once a cycle and twice a day. A day ends when the score reads 100 and the last reward is claimed.
"""
import json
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
OCR_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mission-ocr')
ROW_GO_X = 872
LIST_BOX = (90, 255, 660, 530)        # mission rows (titles + progress)
SCORE_BOX = (380, 184, 500, 205)      # '90/100' over the gauge
SUMMON_LIST = (590, 90, 975, 465)
SUMMON_BUTTON = (172, 498)
SUMMON_CLOSE = (967, 45)
RESULT_OK = (802, 453)
COMMUNITY_CLOSE = (958, 21)
POPUP_GO = (500, 400)
POPUP_CLOSE = (774, 112)
FRIEND_SEND = (452, 164)
FRIEND_OK = (500, 338)
SOCIAL_MAX_YES = (411, 371)          # '소셜 포인트 최대 보유량 … 계속 진행하시겠습니까?' 예
STEPS = ('friend', 'summon')
KEYS = {'friend': ('우정나누기', '소셜포인트'), 'summon': ('소환사의본분', '몬스터소환')}


def today(timezone='Asia/Seoul'):
    return datetime.now(ZoneInfo(timezone)).strftime('%Y-%m-%d')


def squash(text):
    return re.sub(r'\s+', '', text or '')


def ocr(image):
    from .daily_missions import ocr_lines
    return ocr_lines(image)


def crop_box(image, box, scale=3):
    n = image.convert('RGB')
    sx, sy = n.size[0] / SIZE[0], n.size[1] / SIZE[1]
    c = n.crop((int(box[0] * sx), int(box[1] * sy), int(box[2] * sx), int(box[3] * sy)))
    k = scale * SIZE[0] / n.size[0]
    if abs(k - 1) > .05:
        c = c.resize((max(1, int(c.size[0] * k)), max(1, int(c.size[1] * k))), Image.Resampling.LANCZOS)
    return c, scale


def line_centre(line, box, scale):
    ws = line['words']
    x = sum(w['x'] + w['width'] / 2 for w in ws) / len(ws)
    y = sum(w['y'] + w['height'] / 2 for w in ws) / len(ws)
    return [box[0] + x / scale, box[1] + y / scale]


def parse_score(lines):
    for l in lines:
        m = re.search(r'(\d{1,3})\s*/\s*100', l['text'])
        if m:
            return int(m.group(1))
    return None


def parse_rows(lines):
    """Mission rows -> {step: {'y': row centre, 'done': n, 'need': m}} for the steps this cycle can do."""
    rows = {}
    for l in lines:
        text = squash(l['text'])
        for step, keys in KEYS.items():
            if any(k in text for k in keys):
                m = re.search(r'\((\d+)/(\d+)\)', text)
                y = line_centre(l, LIST_BOX, 3)[1]
                rows[step] = {'y': round(y), 'done': int(m.group(1)) if m else None,
                              'need': int(m.group(2)) if m else None}
    return rows


class ExtraVision:
    def __init__(self, directory):
        root = Path(directory) / 'templates' / 'daily_missions'
        self.boxes = json.loads((root / 'extras.json').read_text(encoding='utf8'))
        self.edges = {k: cv2.Canny(np.asarray(Image.open(root / (k + '.png')).convert('RGB')), 60, 150)
                      for k in self.boxes}
        self.unknown = np.asarray(Image.open(root / 'x_unknown_scroll.png').convert('RGB')).astype(np.float32)

    @staticmethod
    def norm(image):
        return np.asarray(image.convert('RGB').resize(SIZE, Image.Resampling.LANCZOS))

    def hit(self, im, name, minimum=.55, margin=12):
        name = 'x_' + name
        x1, y1, x2, y2 = self.boxes[name]
        a = im[max(0, y1 - margin):y2 + margin, max(0, x1 - margin):x2 + margin]
        e = self.edges[name]
        if a.shape[0] < e.shape[0] or a.shape[1] < e.shape[1]:
            return False
        _, s, _, _ = cv2.minMaxLoc(cv2.matchTemplate(cv2.Canny(a, 60, 150), e, cv2.TM_CCOEFF_NORMED))
        return s >= minimum

    def screen(self, image):
        im = self.norm(image)
        if self.hit(im, 'result_ok') and self.hit(im, 'result_info'):
            return 'summon_result'
        if self.hit(im, 'summon_title') and self.hit(im, 'summon_x'):
            ready = self.hit(im, 'summon_word') and self.mana_price(im) and self.unknown_selected(im)
            return 'summon_ready' if ready else 'summon'
        if self.hit(im, 'popup_title') and self.hit(im, 'popup_go'):
            return 'mission_popup'
        if self.hit(im, 'social_yes') and self.hit(im, 'social_no'):
            return 'social_max'
        if self.hit(im, 'friend_ok') and not self.hit(im, 'friend_send_all'):
            return 'friend_dialog'
        if self.hit(im, 'friend_send_all'):
            return 'friend_list'
        return None

    def unknown_selected(self, im):
        """The preview box (top left) shows the 미지의 소환서 icon (12-16 frames: 1.0; other scrolls / none 0.13-0.21)."""
        a = im[40:150, 215:340].astype(np.float32)
        return float(cv2.matchTemplate(a, self.unknown, cv2.TM_CCOEFF_NORMED).max()) >= .8

    @staticmethod
    def mana_price(im):
        """Blue mana icon left of the summon price (never a crystal price)."""
        a = im[502:528, 136:166].astype(int)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        blue = int(((b > 190) & (r < 120) & (g > 90)).sum())
        red = int(((r > 190) & (g < 100) & (b > 80) & (b < 190)).sum())
        return blue >= 25 and red < 10


class MissionExtras:
    """State lives in the daily cycle task under 'extra' (step, sub-phase) and 'extras_day' (tried steps, done)."""

    def __init__(self, cycle):
        self.c = cycle
        self.vision = None
        self.jobs = {}
        self.last_input_mono = 0.0

    @property
    def w(self):
        return self.c.w

    @property
    def t(self):
        return self.c.task

    def options(self):
        return self.c.options

    def enabled(self):
        return self.options().get('complete_to_100', True) is not False

    def day(self):
        d = self.c.w.store.flag(self.c.w.id, 'daily_missions_day') or {}
        if d.get('day') != today(self.options().get('timezone', 'Asia/Seoul')):
            d = {'day': today(self.options().get('timezone', 'Asia/Seoul')), 'tried': [], 'complete': False}
        return d

    def save_day(self, d):
        self.c.w.store.flag(self.c.w.id, 'daily_missions_day', d)

    def complete_today(self):
        return self.enabled() and self.day().get('complete')

    def log(self, text, *args):
        LOG.info('%s daily mission extra ' + text, self.w.id, *args)

    def read(self, image, kind, box):
        entry = self.jobs.get(kind)
        if entry is None:
            if any(not j.done() for j, _ in self.jobs.values()):
                return None
            c, _ = crop_box(image, box)
            self.jobs[kind] = (OCR_POOL.submit(ocr, c), time.monotonic())
            return None
        job, submitted = entry
        if not job.done():
            return None
        self.jobs.pop(kind, None)
        if submitted < self.last_input_mono:
            return None
        return [] if job.exception() else job.result()

    def tap(self, label, point, check, now, gap=1.2):
        w = self.w
        if now - self.c.last_input < gap:
            return False
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():
            return False
        image = w.device.capture()
        if not check(image):
            return False
        w.device.tap([round(v * image.size[i] / SIZE[i]) for i, v in enumerate(point)])
        self.c.last_input = now
        self.last_input_mono = time.monotonic()
        w.expected = None
        self.t['last_action'] = 'extra_' + label
        self.c.save()
        self.log('action=%s %s', label, list(point))
        return True

    def drag(self, label, start, end, now, gap=1.8):
        w = self.w
        if now - self.c.last_input < gap:
            return False
        image = w.device.capture()
        s = [round(v * image.size[i] / SIZE[i]) for i, v in enumerate(start)]
        e = [round(v * image.size[i] / SIZE[i]) for i, v in enumerate(end)]
        w.device.drag(s, e, duration_ms=800)
        self.c.last_input = now
        self.last_input_mono = time.monotonic()
        self.t['last_action'] = 'extra_' + label
        self.c.save()
        self.log('action=%s %s -> %s', label, start, end)
        return True

    def is_screen(self, name):
        return lambda image: self.vision.screen(image) == name

    # -- planning on the mission screen -----------------------------------------
    def plan(self, image, now):
        """No claim and no milestone left. True: an extra step started / waits; False: close the missions."""
        if not self.enabled():
            return False
        if self.vision is None:
            self.vision = ExtraVision(self.w.rec.path.parent)
        d = self.day()
        if d.get('complete'):
            return False
        score_lines = self.read(image, 'score', SCORE_BOX)
        if score_lines is None:
            return True
        score = parse_score(score_lines)
        if score is None:
            self.t['score_unread'] = self.t.get('score_unread', 0) + 1
            self.c.save()
            return self.t['score_unread'] < 3
        self.t.pop('score_unread', None)
        if score >= 100:
            d['complete'] = True
            d['completed_at'] = time.time()
            self.save_day(d)
            self.log('score 100: done for today')
            return False
        todo = [s for s in STEPS if d['tried'].count(s) < 2 and s not in self.t.get('cycle_tried', [])
                and self.allowed(s)]
        if not todo:
            if not self.t.get('logged_none'):
                self.log('score %s: nothing left this cycle can do (tried %s)', score, d['tried'])
                self.t['logged_none'] = True
            return False
        rows_lines = self.read(image, 'rows', LIST_BOX)
        if rows_lines is None:
            return True
        rows = parse_rows(rows_lines)
        for step in todo:
            row = rows.get(step)
            if not row:
                continue
            if row['done'] is not None and row['need'] is not None and row['done'] >= row['need']:
                continue
            d['tried'].append(step)
            self.save_day(d)
            self.t.setdefault('cycle_tried', []).append(step)
            left = (row['need'] - row['done']) if row['done'] is not None and row['need'] else 1
            self.t['extra'] = {'step': step, 'sub': 'popup', 'left': max(1, min(left, 5)), 'summons': 0,
                               'started': time.time(), 'drags': 0}
            self.c.save()
            self.log('score %s -> %s (%s/%s) via 바로가기', score, step, row['done'], row['need'])
            self.tap('row_go', [ROW_GO_X, row['y']], lambda im: self.c.vision.screen(im).get('state') == 'daily_missions', now)
            return True
        # Rows not visible (claimed rows above them): drag the list up to 3 times, then give up for this cycle.
        self.log('score %s: rows for %s not found in %r', score, todo, [l['text'] for l in rows_lines])
        if self.t.get('list_drags', 0) < 3:          # finished rows can sit above the open ones
            self.t['list_drags'] = self.t.get('list_drags', 0) + 1
            self.c.save()
            self.drag('list_up', (500, 480), (500, 300), now)
            return True
        return False

    def allowed(self, step):
        if step == 'summon':
            return bool(self.return_drags())
        return True

    def return_drags(self):
        """Per village: window 3 holds two game accounts (design 40), 'account3#hunik' before 'account3'."""
        routes = self.options().get('summon_return') or {}
        identity = (getattr(self.w, 'account', None) or {}).get('identity')
        if identity:
            return routes.get(self.w.id + '#' + identity) or []
        return routes.get(self.w.id) or []

    # -- screens of an extra step -----------------------------------------------
    def handle(self, image, now):
        """None: not an extra screen (normal daily-mission handling); True/False: handled."""
        e = self.t.get('extra')
        if not e:
            return None
        if self.vision is None:
            self.vision = ExtraVision(self.w.rec.path.parent)
        if time.time() - e['started'] > 300:
            self.log('step %s timed out in %s', e['step'], e['sub'])
            if e.get('closing'):
                self.t.pop('extra', None)
                self.c.save()
                return None
            # Leave through the normal close path (summon X / community X, then the village return).
            e.update(closing=True, no_scroll=True, sent=True, started=time.time() - 210)
            self.c.save()
        screen = self.vision.screen(image)
        if screen == 'mission_popup':
            if e['sub'] == 'popup':
                if self.tap('popup_go', POPUP_GO, self.is_screen('mission_popup'), now):
                    e['sub'] = 'going'
                    self.c.save()
            elif now - self.c.last_input > 3:
                self.tap('popup_close', POPUP_CLOSE, self.is_screen('mission_popup'), now)
            return True
        if e['step'] == 'friend':
            return self.friend(screen, now)
        return self.summon(image, screen, now)

    def friend(self, screen, now):
        e = self.t['extra']
        if screen == 'friend_list':
            if not e.get('sent'):
                if self.tap('send_all', FRIEND_SEND, self.is_screen('friend_list'), now):
                    e['sent'] = True
                    self.c.save()
            elif now - self.c.last_input > 2.5:
                if self.tap('community_close', COMMUNITY_CLOSE, self.is_screen('friend_list'), now):
                    e['sub'] = 'closed'
                    self.c.save()
            return True
        if screen == 'social_max':
            self.tap('social_max_yes', SOCIAL_MAX_YES, self.is_screen('social_max'), now)
            return True
        if screen == 'friend_dialog':
            self.tap('friend_ok', FRIEND_OK, self.is_screen('friend_dialog'), now)
            return True
        if e['sub'] == 'closed':
            self.done('friend sent')
            return None                       # village: the cycle reopens the missions and claims
        return True if now - self.c.last_input < 8 else self.abandon('friend screen not seen')

    def summon(self, image, screen, now):
        e = self.t['extra']
        if screen == 'summon_result':
            if self.tap('summon_ok', RESULT_OK, self.is_screen('summon_result'), now):
                e['summons'] += 1
                e['sub'] = 'after_result'
                self.c.save()
                self.log('summon %s/%s done', e['summons'], e['left'])
            return True
        if screen in {'summon', 'summon_ready'}:
            if e['summons'] >= e['left'] or e.get('no_scroll'):
                if self.tap('summon_close', SUMMON_CLOSE, lambda im: self.vision.screen(im) in {'summon', 'summon_ready'}, now):
                    e['sub'] = 'return'
                    self.c.save()
                return True
            if e['sub'] in {'going', 'popup', 'select'} or (screen == 'summon' and e['sub'] != 'summoning'):
                return self.select_unknown(image, now)
            if screen == 'summon_ready' and e['sub'] == 'summoning' and now - self.c.last_input > 6:
                e['tries'] = e.get('tries', 0) + 1     # the summon tap did not start the animation
                e['sub'] = 'selected' if e['tries'] < 3 else e['sub']
                e['no_scroll'] = e['tries'] >= 3
                self.c.save()
                return True
            if screen == 'summon_ready' and e['sub'] in {'selected', 'after_result'}:
                if self.tap('summon', SUMMON_BUTTON, self.is_screen('summon_ready'), now, gap=1.5):
                    e['sub'] = 'summoning'
                    self.c.save()
                return True
            return True
        if e['sub'] == 'summoning':
            return True                       # animation (SKIP) frames
        if e['sub'] == 'return':
            return self.go_back(image, now)
        return True if now - self.c.last_input < 10 else self.abandon('summon screen not seen')

    def select_unknown(self, image, now):
        e = self.t['extra']
        lines = self.read(image, 'summon_list', SUMMON_LIST)
        if lines is None:
            return True
        hit = next((l for l in lines if '미지의소환서' in squash(l['text'])), None)
        if hit:
            x, y = line_centre(hit, SUMMON_LIST, 3)
            if self.tap('select_unknown', [x, y], lambda im: self.vision.screen(im) in {'summon', 'summon_ready'}, now):
                e['sub'] = 'selected'
                self.c.save()
            return True
        if e.get('list_drags', 0) < 3:
            e['list_drags'] = e.get('list_drags', 0) + 1
            self.c.save()
            self.drag('summon_list_up', (780, 400), (780, 190), now)
            return True
        self.log('미지의 소환서 not in the summon list: closing')
        e['no_scroll'] = True
        self.c.save()
        return True

    def go_back(self, image, now):
        e = self.t['extra']
        o = self.w.rec.recognize(image)
        if o.state != 'dungeon_home':
            return True if now - self.c.last_input < 10 else self.abandon('village not seen after summon')
        if o.facts.get('facility_button') or o.facts.get('menu') == 'repeat':
            self.done('summoned %s, village back (%s drags)' % (e['summons'], e['drags']))
            return None
        drags = self.return_drags()
        if now - self.c.last_input < 1.8:
            return True
        if e['drags'] < len(drags):
            d = drags[e['drags']]
            e['drags'] += 1
            self.c.save()
            self.drag('village_return', d[:2], d[2:], now)
            return True
        if e['drags'] < len(drags) + 2:            # the facility may sit under the bottom menu
            e['drags'] += 1
            self.c.save()
            self.drag('village_return_up', (500, 380), (500, 260), now)
            return True
        LOG.error('%s daily mission: battle facility not found after the summon (%s drags)', self.w.id, e['drags'])
        self.t.pop('extra', None)
        self.c.save()
        self.w.pause('daily_summon_return_unverified')
        return True

    def done(self, note):
        self.log('step %s done: %s', self.t['extra']['step'], note)
        self.t.pop('extra', None)
        self.t['phase'] = 'route'
        self.c.save()

    def abandon(self, note):
        self.log('step %s abandoned: %s', self.t['extra']['step'], note)
        self.t.pop('extra', None)
        self.c.save()
        return None
