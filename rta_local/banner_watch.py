"""Fast skill-banner watcher (design 29 B, 2026-11-26).

User: "스킬을 발동할 때는 스킬 이름을 외치게 되어 있으니 프레임을 초당 30장 이상 인식하게끔". The banner was only checked
inside describe() (about 2.5 frames/s, skipped while OCR ran ~1 s), so most banners were missed or read mid-fade.

One thread per account reads frames straight from the device while a battle runs and it is not our input turn,
up to `banner.fps` (default 20) per second. Each frame: resize to 1000x562 and the cheap pixel test
(skill_banner.find_array). Boxes at the same place (+-40 px) within 0.4 s are one banner event; the frame with the
best ink x outline score is kept. When the banner is gone for 0.3 s (or after 1.6 s) that one frame is OCR'd once
(adapter.banner_ocr -> dictionary match -> publisher.note_enemy_skill).
"""
import logging
import threading
import time

import cv2
import numpy as np

LOG = logging.getLogger('swmanager')


class BannerWatcher:
    SAME_PX = 40
    GAP_S = .4
    END_S = .3
    MAX_EVENT_S = 1.6

    # 2026-11-29 (user: 매 턴 1초 안에 공격): the three accounts share one process (GIL). While any account is choosing
    # its move, the other accounts' watchers yield so that account's describe() is not slowed (00:23: 0.8-1.4 s per
    # turn frame with three accounts in World Arena). A banner missed then is only a threat-overlay hint.
    ALL = []

    def __init__(self, adapter, device, fps=20.0):
        BannerWatcher.ALL.append(self)
        self.adapter = adapter
        self.device = device
        self.period = 1.0 / max(1.0, float(fps))
        self.stop = threading.Event()
        self.event = None          # {'box','first','last','score','image'}
        self.metrics = {'frames': 0, 'events': 0, 'ocr': 0, 'busy_skips': 0, 'window_frames': 0, 'window_start': time.monotonic()}
        self.thread = threading.Thread(target=self.run, daemon=True, name='banner-watch-' + str(getattr(adapter, 'account', '')))

    def start(self):
        self.thread.start()
        return self

    def own_turn(self):
        """Our input turn, including 'turn_pending' after a skill was chosen (adapter.own_turn).

        2026-11-27 (user: "월드아레나 수정 후 자꾸 멈추는게 많네"): with the watcher reading and OCR-ing at 20 fps per
        account during turn_pending, describe() of the turn shared the GIL with it. describe p90 rose from 50-130 ms
        to 200-290 ms (accounts 1/3 together) and stale_frame stalls per skill doubled (0.21 -> 0.39, 0.16 -> 0.34).
        Enemy banners do not appear while we choose; our turn belongs to describe()."""
        return bool(getattr(self.adapter, 'own_turn', False))

    def other_turn(self):
        return any(w is not self and not w.stop.is_set() and w.own_turn() for w in list(BannerWatcher.ALL))

    def active(self):
        a = self.adapter
        if self.other_turn():
            self.metrics['other_turn_skips'] = self.metrics.get('other_turn_skips', 0) + 1
            return False
        return (bool(getattr(a, 'combat', False)) and not self.own_turn()
                and a.__dict__.get('last_stage_seen') in ('animation', 'turn_pending', 'opponent_turn'))

    def run(self):
        from rta_local.skill_banner import find_array
        while not self.stop.is_set():
            started = time.monotonic()
            try:
                if not self.active():
                    self.flush(force=True)
                    time.sleep(.15)
                    continue
                # Renderer only, and only when it is free: never an ADB read, never a wait for the main loop.
                renderer = getattr(self.device, 'renderer', None)
                image = renderer.try_capture() if renderer is not None else None
                if image is None:
                    self.metrics['renderer_busy'] = self.metrics.get('renderer_busy', 0) + 1
                    time.sleep(self.period)
                    continue
                small = cv2.resize(np.asarray(image), (1000, 562), interpolation=cv2.INTER_LINEAR)
                boxes = find_array(small)
                self.metrics['frames'] += 1
                self.metrics['window_frames'] += 1
                now = time.monotonic()
                self.metrics['active_s'] = self.metrics.get('active_s', 0.0) + (now - started) + max(0.0, self.period - (now - started))
                if boxes:
                    box = boxes[0]
                    x, y, w, h = box
                    patch = small[y:y + h, x:x + w].astype(np.int16)
                    ink = ((patch.min(2) > 228) & (patch.max(2) - patch.min(2) < 30)).mean()
                    dark = (patch.max(2) < 70).mean()
                    score = float(ink * dark)
                    ev = self.event
                    if ev and now - ev['last'] <= self.GAP_S and abs(ev['box'][0] - x) + abs(ev['box'][1] - y) <= self.SAME_PX:
                        ev['last'] = now
                        if score > ev['score']:
                            ev.update(score=score, box=box, image=image)
                    else:
                        self.flush(force=True)
                        self.event = {'box': box, 'first': now, 'last': now, 'score': score, 'image': image}
                    if now - self.event['first'] >= self.MAX_EVENT_S:
                        self.flush(force=True)
                else:
                    self.flush()
                self.report()
            except Exception:
                LOG.exception('%s banner watch frame failed', getattr(self.adapter, 'account', ''))
                time.sleep(.5)
            left = self.period - (time.monotonic() - started)
            if left > 0:
                time.sleep(left)

    def flush(self, force=False):
        ev = self.event
        if not ev or (not force and time.monotonic() - ev['last'] < self.END_S):
            return
        self.event = None
        self.metrics['events'] += 1
        if self.own_turn():
            # never start an OCR job (~0.2-1 s of CPU) once our turn has begun
            self.metrics['own_turn_skips'] = self.metrics.get('own_turn_skips', 0) + 1
            return
        if self.adapter.banner_ocr_busy():
            self.metrics['busy_skips'] += 1
            return
        self.metrics['ocr'] += 1
        self.adapter.submit_banner_ocr(ev['image'], ev['box'], source='watch')

    def report(self):
        m = self.metrics
        if m['window_frames'] >= 300:
            took = m.get('active_s', 0.0) or (time.monotonic() - m['window_start'])
            # fps over the time the watcher was actually capturing (enemy turns), not wall time incl. our turns
            LOG.info('%s banner watch fps=%.1f events=%d ocr=%d busy_skips=%d renderer_busy=%d own_turn_skips=%d', getattr(self.adapter, 'account', ''),
                     m['window_frames'] / max(.001, took), m['events'], m['ocr'], m['busy_skips'], m.get('renderer_busy', 0),
                     m.get('own_turn_skips', 0))
            m['active_s'] = 0.0
            m['window_frames'] = 0
            m['window_start'] = time.monotonic()
