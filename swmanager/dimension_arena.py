"""Dimension Arena (차원 아레나) — spend all dimension-arena wings on the leftmost opponent.

User 2026-11-13: a new arena mode. The match list shows three opponents
(+12 / +11 / +10, left to right; a win-streak bonus adds +1 to all three).
Always fight the LEFTMOST opponent (user 2026-11-13, later: points do not
matter) until the purple wings are 0.
Design and screen map: docs/design/17-dimension-arena.md.
"""
import json
import logging
import re
import time
from pathlib import Path
import numpy as np
from PIL import Image

LOG = logging.getLogger('swmanager')
SIZE = (1000, 562)

# Fixed controls (1000x562), measured on account1 2026-11-13.
CHOICE_CARD = [792, 290]      # 3-card arena choice -> 차원 아레나
LOBBY_FIGHT = [862, 398]      # 대전하기
LOBBY_BACK = [946, 525]       # 뒤로가기 -> village
LIST_FIGHT = {'left': [285, 389], 'middle': [497, 389], 'right': [710, 389]}
LIST_CLOSE = [843, 95]
PREP_START = [869, 398]
PREP_CANCEL = [869, 497]
BATTLE_AUTO = [111, 523]
RESULT_TAP = [500, 450]
WINGS_BOX = (50, 523, 125, 552)   # include the leading digit of 10..30, not only 0/30
INCOMPLETE_NO = [586, 339]   # '모든 슬롯에 몬스터가 배치되지 않았습니다' -> 아니오 (2026-12-05)
EMPTY_SLOTS = ('leader', 'left', 'right', 'bottom')   # prep_slot_empty_* templates (2026-12-05)
DRAW_YES = [411, 370]         # '전투를 무승부로 종료하시겠습니까?' -> 예 (2026-12-05 18:30)
DRAW_BUTTON = [82, 94]        # in-battle 'DRAW' button (top left) of a long stalemate (2026-12-05)
DRAW_TEXT_BOX = (34, 80, 125, 110)   # its 'DRAW' letters; matched as a brightness-free mask
# 2026-12-15: opponent card parts used to recognise the same opponent again (draw -> never again).
CARD_NAME = (-85, 270, 85, 302)      # name line, x relative to the card's 전투 button centre
CARD_AVATAR = (-36, 192, 36, 262)    # profile picture
AVOID_NAME, AVOID_AVATAR = .975, .93  # different cards: name .90-.95, picture .60-.79; same card 1.00
AVOID_KEEP = 60
INPUT_SPACING = 1.2
STALL_SECONDS = 900


class DimensionArenaVision:
    def __init__(self, directory):
        self.root = Path(directory) / 'templates' / 'dimension_arena'
        path = self.root / 'specs.json'
        self.specs = json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
        self.templates = {k: np.asarray(Image.open(self.root / f'{k}.png').convert('RGB'), np.float32)
                          for k in self.specs if (self.root / f'{k}.png').exists()}
        # 2026-12-15 옥절: the first mask (12-05) is the button dimmed by the confirmation popup (thin strokes);
        # the plain bright button has thicker letters (IoU .57). Either sample counts.
        self.draw_masks = [np.asarray(Image.open(p).convert('L')) > 127 for p in
                           (self.root / 'battle_draw_button_mask.png', self.root / 'battle_draw_button_mask_2.png')
                           if p.exists()]
        self.draw_mask = self.draw_masks[0] if self.draw_masks else None
        self.enabled = False
        self.avoid = []          # [(name, avatar)] float32 crops of opponents never challenged again
        self.last_list = None    # the last verified opponent-list frame (1000x562)

    def draw_button(self, im):
        """2026-12-05 user (via 옥절 session): "다에계정처럼 차레나도 draw나오면 누르도록".

        The only sample is dimmed by the confirmation popup, so compare the shape of the bright,
        colourless 'DRAW' letters (IoU), not their brightness. Own sample 1.00, 70 other arena frames <= .08."""
        if not self.draw_masks:
            return False
        a = np.asarray(im.crop(DRAW_TEXT_BOX), np.float32)
        g = a.mean(2); s = a.max(2) - a.min(2)
        m = (g > max(90, .72 * float(np.percentile(g, 99)))) & (s < 45)
        for ref in self.draw_masks:
            if m.shape != ref.shape:
                continue
            union = int((m | ref).sum())
            if union > 0 and float((m & ref).sum()) / union >= .6:
                return True
        return False

    @staticmethod
    def card(im, slot):
        """(name, avatar) crops of one opponent card on the list (1000x562)."""
        cx = LIST_FIGHT[slot][0]
        return tuple(np.asarray(im.crop((cx + b[0], b[1], cx + b[2], b[3])), np.float32) for b in (CARD_NAME, CARD_AVATAR))

    @staticmethod
    def similar(im, slot, crop, box, margin=4):
        import cv2
        cx = LIST_FIGHT[slot][0]
        a = np.asarray(im.crop((cx + box[0] - margin, box[1] - margin, cx + box[2] + margin, box[3] + margin)), np.float32)
        h, w = crop.shape[:2]
        if a.shape[0] < h or a.shape[1] < w:
            return 0.0
        _, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(a, crop, cv2.TM_SQDIFF))
        return 1 - float(np.mean(np.abs(a[y:y + h, x:x + w] - crop))) / 255

    def avoided(self, im):
        """User 2026-12-15: a dimension-arena draw opponent is never challenged again. Both the name line
        and the profile picture must match one saved opponent."""
        out = []
        for slot in LIST_FIGHT:
            for name, avatar in self.avoid:
                if (self.similar(im, slot, name, CARD_NAME) >= AVOID_NAME
                        and self.similar(im, slot, avatar, CARD_AVATAR) >= AVOID_AVATAR):
                    out.append(slot); break
        return out

    def score(self, im, name):
        import cv2
        x1, y1, x2, y2 = self.specs[name]['roi']; m = 6
        a = np.asarray(im.crop((x1 - m, y1 - m, x2 + m, y2 + m)), np.float32)
        t = self.templates[name]; h, w = t.shape[:2]
        _, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(a, t, cv2.TM_SQDIFF))
        return 1 - float(np.mean(np.abs(a[y:y + h, x:x + w] - t))) / 255

    def hit(self, im, name):
        return name in self.templates and self.score(im, name) >= self.specs[name].get('threshold', .93)

    def wings(self, image, bank):
        from .numeric import _read_text
        box = [round(v * image.size[i % 2] / SIZE[i % 2]) for i, v in enumerate(WINGS_BOX)]
        crops=(image.crop(box),image.resize(SIZE,Image.Resampling.LANCZOS).crop(WINGS_BOX))
        readings=[]
        for crop in crops:
            values=[v for f in (.6,.7,.8,.9) if (v:=_read_text(crop,bank,f)) and re.fullmatch(r'\d{1,2}/30',v)]
            if len(values)<2 or len(set(values))!=1:return None
            count=int(values[0].split('/')[0])
            if not 0<=count<=30:return None
            readings.append(count)
        if readings[0]==readings[1]:return readings[0]
        return None

    def battle_auto(self, im):
        on, off = self.score(im, 'battle_auto_on'), self.score(im, 'battle_auto_off')
        if max(on, off) >= .93:
            return on > off
        # The translucent button shows the changing arena floor behind it.
        # Match the white pause/play symbol without those background colors.
        box = (96, 510, 126, 540)
        def white(a):
            return (a.min(2) > 200) & (a.max(2) - a.min(2) < 40)
        actual = white(np.asarray(im.crop(box), np.float32))
        scores = []
        for name in ('battle_auto_on', 'battle_auto_off'):
            x, y, _, _ = self.specs[name]['roi']
            template = self.templates[name][box[1]-y:box[3]-y, box[0]-x:box[2]-x]
            expected = white(template)
            scores.append(float(np.logical_and(actual, expected).sum()) /
                          max(1, int(np.logical_or(actual, expected).sum())))
        if max(scores) >= .94 and abs(scores[0] - scores[1]) >= .10:
            return scores[0] > scores[1]
        return None

    def facts(self, image, normalized, bank):
        """Only called while a dimension-arena run is active (shared arena art)."""
        if not self.enabled or not self.templates:
            return None
        im = normalized
        if self.hit(im, 'list_title'):
            self.last_list = im
            avoid = self.avoided(im) if self.avoid else []
            return {'state': 'darena_list', 'avoid': avoid} if avoid else {'state': 'darena_list'}
        # 2026-12-05 17:50 new season: the game asks '모든 슬롯에 몬스터가 배치되지 않았습니다.
        # 이대로 전투를 진행하시겠습니까?' after 전투시작 with an empty slot. Only '아니오' is answered.
        if self.hit(im, 'prep_incomplete_popup'):
            return {'state': 'darena_deck_incomplete', 'no_xy': list(INCOMPLETE_NO)}
        # 2026-12-05 18:30 account1: an 8-minute stalemate; the game itself asked '전투 결과가 무승부로
        # 처리되며, 승점에는 변동이 없습니다. 전투를 무승부로 종료하시겠습니까?' (no input of ours).
        if self.hit(im, 'battle_draw_popup'):
            return {'state': 'darena_draw_confirm', 'yes_xy': list(DRAW_YES)}
        # The old title sample contains a translucent chat banner. Matching
        # that accidental shading delayed the next start until another banner
        # appeared. Purple dimension-wing cost + both fixed button labels
        # identify preparation independently of the chat-covered header.
        empty = [k for k in EMPTY_SLOTS if self.hit(im, 'prep_slot_empty_' + k)]
        if (all(self.hit(im, n) for n in ('prep_dimension_wing','prep_start_label','prep_cancel_label'))
                or self.hit(im, 'prep_header') and self.hit(im, 'prep_start')
                # 2026-12-05: an empty deck dims 전투시작, so 전투취소 + four empty slots also identify it.
                or len(empty) == len(EMPTY_SLOTS) and self.hit(im, 'prep_cancel_label')):
            return {'state': 'darena_prep', 'empty_slots': empty} if empty else {'state': 'darena_prep'}
        if self.hit(im, 'tab_active') and self.hit(im, 'lobby_wing'):
            if self.hit(im, 'lobby_fight'):
                return {'state': 'darena_lobby', 'darena_wings': self.wings(image, bank)}
            # 2026-12-05 new season: no defense deck -> the 대전하기 button is grey (disabled).
            if self.hit(im, 'lobby_fight_disabled'):
                return {'state': 'darena_lobby', 'darena_wings': self.wings(image, bank), 'fight_disabled': True}
        if self.hit(im, 'result_replay'):
            draw = self.hit(im, 'result_draw')
            return {'state': 'darena_result', 'victory': not draw and self.hit(im, 'result_victory'), 'draw': draw}
        auto = self.battle_auto(im)
        if auto is not None:
            return {'state': 'darena_battle', 'auto': auto, 'draw_button': self.draw_button(im)}
        if self.draw_button(im):
            return {'state': 'darena_battle', 'auto': None, 'draw_button': True}
        if self.hit(im, 'choice_card'):
            # 2026-11-27 17:11: game maintenance shows '점검 중' over the Dimension Arena card.
            return {'state': 'darena_choice', 'maintenance': self.hit(im, 'choice_maintenance')}
        return None


class DimensionArenaCycle:
    """One request = fight the leftmost opponent until the purple wings are 0."""
    FLAG = 'dimension_arena_task'
    RECOVERY_STATES = frozenset({'darena_choice', 'darena_lobby', 'darena_list',
                                'darena_prep', 'darena_battle', 'darena_result', 'darena_deck_incomplete',
                                'darena_draw_confirm'})

    def __init__(self, worker):
        self.w = worker
        self.task = worker.store.flag(worker.id, self.FLAG) or {}
        if self.task.get('enabled'):
            # 2026-11-19 19:55 account1: the stall clock kept the time from before
            # the restart (and before a 17-min block), so the first frame after
            # the restart failed the request. Observation restarts with the manager.
            self.task['progress_at'] = time.time(); self.save()
        self.callback = None
        self.last_input = -1e9
        self.last_state = None
        self.load_avoid()

    def avoid_dir(self):
        return Path(self.w.cfg.get('data_dir', 'data-runtime')) / 'darena-avoid' / self.w.id

    def load_avoid(self):
        """User 2026-12-15: opponents of a dimension-arena draw are never challenged again (per account)."""
        vision = getattr(self.w.rec, 'darena', None)
        if vision is None or not hasattr(vision, 'avoid'):
            return
        crops = []
        for entry in self.w.store.flag(self.w.id, 'darena_avoid') or []:
            try:
                crops.append(tuple(np.asarray(Image.open(entry[k]).convert('RGB'), np.float32) for k in ('name', 'avatar')))
            except Exception:
                LOG.warning('%s dimension arena: avoid entry unreadable %s', self.w.id, entry)
        vision.avoid = crops

    def remember_pick(self, slot):
        """Keep the chosen card (name line + picture) until this match's result is read."""
        vision = getattr(self.w.rec, 'darena', None)
        im = getattr(vision, 'last_list', None)
        if im is None:
            self.task.pop('picked', None); return
        self.drop_pick()
        folder = self.avoid_dir(); folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        paths = {}
        for key, crop in zip(('name', 'avatar'), vision.card(im, slot)):
            paths[key] = str(folder / f'pick-{stamp}-{key}.png')
            Image.fromarray(crop.astype(np.uint8)).save(paths[key])
        self.task['picked'] = dict(paths, slot=slot, at=time.time())

    def drop_pick(self):
        """Delete the remembered card files of a match that did not end in a draw."""
        picked = self.task.pop('picked', None) or {}
        for key in ('name', 'avatar'):
            try:
                if picked.get(key):
                    Path(picked[key]).unlink()
            except OSError:
                pass

    def avoid_picked(self):
        """A draw: the picked opponent joins this account's never-again list (most recent AVOID_KEEP)."""
        picked = self.task.get('picked')
        if not picked:
            LOG.warning('%s dimension arena: draw without a remembered opponent card', self.w.id)
            return
        entries = list(self.w.store.flag(self.w.id, 'darena_avoid') or [])
        entries.append({'name': picked['name'], 'avatar': picked['avatar'], 'at': time.time(), 'slot': picked.get('slot')})
        self.w.store.flag(self.w.id, 'darena_avoid', entries[-AVOID_KEEP:])
        LOG.info('%s dimension arena: draw opponent (%s card) added to the never-again list (%d)',
                 self.w.id, picked.get('slot'), len(entries[-AVOID_KEEP:]))
        self.load_avoid()

    @property
    def active(self):
        return bool(self.task.get('enabled'))

    def save(self):
        self.w.store.flag(self.w.id, self.FLAG, self.task)

    def request(self, command_id, callback):
        w = self.w
        if self.active:
            raise ValueError('차원 아레나 날개 소모를 이미 진행 중입니다')
        if w.operation or w.store.unresolved(w.id):
            raise ValueError('진행 중인 구매·판매 확인 후 요청해 주세요')
        if w.store.flag(w.id, 'manual_pause') or w.emergency.is_set():
            raise ValueError('계정이 일시정지 중입니다. 재개 후 요청해 주세요')
        if w.paused.is_set():
            w.resume()
        ticket = w.remote_ticket or {}
        # 2026-12-13 15:06 칸다소바 (kakao '전체 차원아레나 시작'): the game-start order's death30 ticket
        # ('morning-…-death') was still pending, so it expired during the fights at 15:11 and paused the
        # account (remote_command_timeout). Automatic tickets (idle return, game-start order) give way to
        # this user request; the order waits for the request and retries its dungeon step. All accounts.
        if ticket.get('initial') or str(ticket.get('id', '')).startswith(('morning-', 'home-')):
            w.finish_remote('cancelled',w.name+': 차원아레나 요청으로 자동 던전 이동 종료')
        w.expected=None
        self.task = {'enabled': True, 'id': command_id, 'phase': 'enter', 'started': time.time(),
                     'progress_at': time.time(), 'fought': 0, 'wins': 0, 'wings': None}
        dimension = w.dimension_cycle
        if dimension.active and not dimension.exiting:
            self.task['background_dimension'] = {'started': dimension.task.get('started'),
                                                  'region': dimension.current()}
        self.callback = callback
        self.save()
        LOG.info('%s dimension arena: request accepted (leftmost opponent until wings are 0)', w.id)

    def finish(self, status, detail):
        cid, cb = self.task.get('id'), self.callback
        self.task.update(enabled=False, finished=time.time(), phase='done', result=status)
        self.save()
        self.w.expected = None
        LOG.info('%s dimension arena: %s (%s)', self.w.id, status, detail)
        if cb and cid:
            cb(cid, status, self.w.name + ': ' + detail)

    def end_for_maintenance(self, o, now):
        """Dimension Arena under game maintenance: leave the chooser (back) and end the request without a pause."""
        if self.tap(o, 'darena_maintenance_back', [950, 514], now):
            self.finish('failed', '차원 아레나 점검 중 · 점검이 끝난 뒤 다시 요청하세요 · ' + self.summary())
        return True

    def end_for_deck(self, kind):
        """2026-12-05 new season: an empty attack/defense deck. Never start; leave and end the request.

        The return phase cancels the preparation, leaves the lobby and finishes on the village frame
        with the 'deck_missing' message (no pause, normal management continues)."""
        t = self.task
        if not t.get('deck_missing'):
            t['deck_missing'] = kind
            LOG.warning('%s dimension arena: %s deck is empty (new season) — leaving without a fight', self.w.id, kind)
        t['phase'] = 'return'; self.save()
        return True

    def summary(self):
        t = self.task
        return f"{t.get('fought', 0)}판 {t.get('wins', 0)}승" + (f" {t['draws']}무" if t.get('draws') else '')

    def adopt_leftover(self):
        """2026-12-12 18:23 칸다소바: resumed on a Dimension Arena screen (VICTORY) with no request left, the screen
        was unknown (this vision is enabled only while a request runs) -> unknown_screen_persisted. Settle the screen
        and walk home without spending a wing; ends 'cancelled' at the village with no requester."""
        now = time.time()
        self.task = {'enabled': True, 'id': None, 'phase': 'return', 'stop_for_activity': True, 'leftover': True,
                     'started': now, 'progress_at': now, 'fought': 0, 'wins': 0, 'wings': None}
        self.callback = None
        self.save()
        LOG.info('%s dimension arena: leftover screen after a stop; closing it and returning home', self.w.id)

    def return_for_activity(self):
        """Finish the current match, without spending another wing, then yield."""
        if self.active and not self.task.get('stop_for_activity'):
            self.task['stop_for_activity']=True
            self.save()

    def background_dimension(self):
        context = self.task.get('background_dimension')
        dimension = self.w.dimension_cycle
        if (context and dimension.active and not dimension.exiting
                and dimension.task.get('started') == context.get('started')
                and dimension.current() == context.get('region')):
            return dimension
        return None

    def tap(self, o, name, xy, now):
        if now - self.last_input < INPUT_SPACING and o.state == self.last_state:
            return False
        sent = self.w.arena_cycle.tap(o, name, xy, now)
        if sent:
            self.last_input = now; self.last_state = o.state
            self.task['progress_at'] = time.time(); self.save()
            LOG.info('%s dimension arena action=%s state=%s', self.w.id, name, o.state)
        return sent

    def tick(self, o, now):
        if not self.active:
            return False
        w = self.w; t = self.task; s = o.state; f = o.facts
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():
            return True
        if w.operation or w.store.unresolved(w.id):
            return False                     # the audited sale/purchase finishes first
        dimension = getattr(w, 'dimension_cycle', None)
        if (s in {'dimension_preparation', 'dimension_list', 'dimension_regions'} and dimension is not None
                and dimension.active and not dimension.exiting and not dimension.task.get('inflight')
                and dimension.task.get('phase') not in {'running', 'starting'}):
            # 2026-11-19 19:38 account1: requested while an automatic Inferas batch
            # stood on its preparation screen (not started). That batch was kept
            # as 'background' and this cycle held its screens without any input,
            # so nothing ever moved. The not-started batch closes its own windows.
            return False
        if s=='arena_server_notice':
            self.tap(o,f.get('arena_action') or 'arena_server_notice_close',f.get('arena_xy'),now)
            return True # A server-end overlay can cover the route into this Arena too.
        if w.streak < 2 and s.startswith('darena_'):
            return True
        # An automatic battle can run without any input. A verified battle or
        # result is progress, including a result reached while management paused.
        wall = time.time()
        if s in {'darena_battle', 'darena_result'} and w.streak >= 2 and wall - t.get('progress_at', 0) > 10:
            t['progress_at'] = wall; self.save()
        if time.time() - t.get('progress_at', time.time()) > STALL_SECONDS:
            self.finish('failed', '차원 아레나 화면 확인 시간이 지났습니다 · ' + self.summary())
            w.pause('dimension_arena_unverified')
            return True
        interrupted=bool(t.get('stop_for_activity'))
        background = None if interrupted else self.background_dimension()
        if interrupted and s in {'darena_battle','darena_result'} and t.get('phase') in {'return','return_dimension'}:
            t['phase']='fight';self.save() # Actual combat/result still needs settlement.
        if interrupted and s not in {'darena_battle','darena_result','unknown','loading'}:
            t['phase']='return';self.save()
        if interrupted and s in {'unknown','loading'}:return True
        if s == 'darena_draw_confirm':
            # 2026-12-05 18:30: a stalemate; a draw keeps the points (user 11-13: points do not matter, spend the wings).
            self.tap(o, 'darena_draw_yes', f.get('yes_xy') or DRAW_YES, now)
            return True
        if s == 'darena_deck_incomplete':
            # 2026-12-05: '이대로 전투를 진행하시겠습니까?' — never '예'; 아니오, then leave (new-season empty deck).
            if self.tap(o, 'darena_incomplete_no', f.get('no_xy') or INCOMPLETE_NO, now):
                self.end_for_deck('공격')
            return True
        if t.get('phase') in {'return', 'return_dimension'}:
            if s=='darena_prep':
                self.tap(o,'darena_cancel_preparation',PREP_CANCEL,now);return True
            if s=='darena_choice':
                if f.get('maintenance'):return self.end_for_maintenance(o,now)
                self.tap(o,'darena_choose',CHOICE_CARD,now);return True
            if s=='dungeon_map' and f.get('world_return_xy'):
                self.tap(o,'darena_return_home',f['world_return_xy'],now);return True
            if s == 'darena_lobby':
                self.tap(o, 'darena_back', LOBBY_BACK, now); return True
            if s in {'darena_list'}:
                self.tap(o, 'darena_close_list', LIST_CLOSE, now); return True
            if background:
                if s in {'dimension_running', 'dimension_finished', 'dimension_defeat',
                         'dimension_shortage', 'dimension_rewards_pending'}:
                    if f.get('region') not in (None, background.current()):return True
                    if s in {'dimension_running', 'dimension_finished'} and f.get('stage') != 5:return True
                    if w.streak < 2:return True
                    self.finish('succeeded', '차원 아레나 날개 소모 완료 · ' + self.summary() + ' · 인페라스 진행창 복귀 확인')
                    return False             # same batch resumes or settles its result
                if s in {'dungeon_home', 'dungeon_return'}:
                    if t.get('phase') != 'return_dimension':
                        t['phase'] = 'return_dimension'; self.save()
                    return background.tick(o, now)
                return s.startswith(('darena_', 'dimension_'))
            if s in {'dungeon_home', 'running', 'finished', 'sold'}:
                if interrupted:
                    self.finish('cancelled','새 관리로 전환 · '+self.summary())
                    return False
                if t.get('all_avoided'):
                    self.finish('succeeded', '차원 아레나 상대 3명이 모두 예전 무승부 상대라 멈춤(날개 %s개 남김) · %s'
                                % (t.get('wings') if t.get('wings') is not None else '?', self.summary()))
                    return False
                if t.get('deck_missing'):
                    # 2026-12-05 new season: the deck was empty; no pause, normal management continues.
                    self.finish('failed', '차원 아레나 새 시즌 %s 덱이 비어 있어 진행하지 않았습니다 · 게임에서 덱 배치 후 다시 요청 · %s'
                                % (t['deck_missing'], self.summary()))
                    return False
                detail=('차원 아레나 날개 0개 확인 · 전투 없이 복귀' if t.get('fought',0)==0 and t.get('wings')==0
                        else '차원 아레나 날개 소모 완료 · ' + self.summary())
                self.finish('succeeded', detail)
                return False                 # normal management resumes on this frame
            return s.startswith('darena_')
        if background and s in {'dimension_running', 'dimension_finished'}:
            if f.get('region') == background.current() and f.get('stage') == 5:
                self.tap(o, 'darena_fold_dimension', [934, 79], now)
            return True                     # fold only; never stop/restart the batch
        if s == 'darena_lobby':
            wings = f.get('darena_wings')
            if type(wings) is int:
                t['wings'] = wings; self.save()
            if wings == 0:
                # Keep the actual zero-wing screen as evidence. Never infer
                # zero from an unreadable counter or reuse another arena's wings.
                if not t.get('zero_wings_verified_at') and hasattr(w.rec,'darena'):
                    image=w.device.capture();fresh=w.rec.recognize(image)
                    if fresh.state!='darena_lobby' or fresh.facts.get('darena_wings')!=0:return True
                    proof=Path(w.cfg['data_dir'])/'darena-evidence'/w.id/(str(t['id'])+'-zero.png')
                    proof.parent.mkdir(parents=True,exist_ok=True);image.save(proof)
                    t.update(zero_wings_verified_at=time.time(),zero_wings_capture=str(proof));self.save()
                t['phase'] = 'return'; self.save()
                self.tap(o, 'darena_back', LOBBY_BACK, now)
                return True
            if wings is None:
                return True                  # read again on the next frame
            if f.get('fight_disabled'):
                return self.end_for_deck('방어')   # 2026-12-05: grey 대전하기 (new season, no defense)
            t['phase'] = 'fight'; self.save()
            self.tap(o, 'darena_fight', LOBBY_FIGHT, now)
            return True
        if s == 'darena_list':
            # User 2026-11-13 (later): always the leftmost opponent, whatever
            # its points (the list is ordered high -> low, left -> right).
            # User 2026-12-15: skip an opponent we drew with before (the next card to the right).
            avoid = set(f.get('avoid') or ())
            slot = next((k for k in ('left', 'middle', 'right') if k not in avoid), None)
            if slot is None:
                if self.tap(o, 'darena_close_list', LIST_CLOSE, now):
                    t['all_avoided'] = True; t['phase'] = 'return'; self.save()
                    LOG.info('%s dimension arena: all three opponents are draw opponents; ending', w.id)
                return True
            if slot != 'left':
                LOG.info('%s dimension arena: skipping draw opponents %s, picking %s', w.id, sorted(avoid), slot)
            if self.tap(o, 'darena_pick_' + slot, LIST_FIGHT[slot], now):
                self.remember_pick(slot); self.save()
            return True
        if s == 'darena_prep':
            if f.get('empty_slots'):
                # 2026-12-05 17:50: a half-filled new-season deck was started -> game warning popup.
                return self.end_for_deck('공격')
            if self.tap(o, 'darena_start', PREP_START, now):
                t['in_battle'] = True; self.save()
            return True
        if s == 'darena_battle':
            if f.get('draw_button'):
                # 2026-12-05: a stalemate offers DRAW; end it (the popup is answered '예' above).
                self.tap(o, 'darena_draw', DRAW_BUTTON, now)
                return True
            if not f.get('auto'):
                self.tap(o, 'darena_auto', BATTLE_AUTO, now)
            return True
        if s == 'darena_result':
            if t.get('in_battle'):
                result = 'draw' if f.get('draw') else 'victory' if f.get('victory') else 'defeat'   # draw: 2026-12-05
                t.update(in_battle=False, fought=t.get('fought', 0) + 1, wins=t.get('wins', 0) + (result == 'victory'),
                         draws=t.get('draws', 0) + (result == 'draw'))
                if result == 'draw':
                    self.avoid_picked()      # user 2026-12-15: never challenge this opponent again
                    t.pop('picked', None)
                else:
                    self.drop_pick()
                self.save()
                LOG.info('%s dimension arena: %s (%s)', w.id, result, self.summary())
                try:
                    from .battle_log import shared
                    shared(w.cfg['data_dir']).battle(w.id, 'dimension_arena', result)
                except Exception:
                    LOG.exception('battle log failed')
            self.tap(o, 'darena_result_close', RESULT_TAP, now)
            return True
        if s == 'darena_choice':
            if f.get('maintenance'):
                return self.end_for_maintenance(o, now)
            self.tap(o, 'darena_choose', CHOICE_CARD, now)
            return True
        # Route to the arena building: the Arena's own verified home/map controls.
        layout = f.get('arena_layout', '')
        action, xy = f.get('arena_action'), f.get('arena_xy')
        if s in {'running', 'finished', 'sold'} and not w.expected:
            if s == 'running':
                self.tap(o, 'darena_fold_repeat', [934, 81], now); return True
            return False                     # settle a finished repeat first (sale/restart)
        if s == 'dungeon_home' and (f.get('menu') != 'basic' or action == 'arena_deselect'):
            # 2026-11-13 14:16: the fixed arena_xy (218,420) selected a building
            # (menu 'facility') again and again. Clear the menu on the verified
            # empty ground, exactly as the Arena does.
            if f.get('deselect_xy'):
                self.tap(o, 'darena_deselect', f['deselect_xy'], now)
            return True
        if (s == 'dungeon_home' or layout.startswith(('arena_home', 'arena_world'))) and action and xy:
            if action in {'arena_world', 'arena_building'}:
                self.tap(o, 'darena_' + action, xy, now); return True
        if s == 'dungeon_promotion':
            return False
        if background and s == 'dungeon_home':return True
        return s.startswith(('darena_', 'arena_'))
