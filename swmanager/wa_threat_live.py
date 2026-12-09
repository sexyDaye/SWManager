"""Live threat publishing + match observation for World Arena (design 25 §11, O1 / D4 / §13; 2026-11-25).

ThreatPublisher.update() runs on every own-turn frame (<= 50 ms apart):
  * keeps one rta_local.threat.EnemyState per (match, enemy uid), bound to its identified com2us id,
  * computes threat for every visible enemy and writes data-runtime/wa-threat-live-<account>.json
    atomically (temp file + replace) for the overlay (tools/wa_threat_overlay.py),
  * when a new own turn starts, appends the HP change since our previous turn to
    data-runtime/wa-observe/YYYYMMDD.jsonl (damage the enemies dealt in between: dealer evidence D4),
  * match log (2026-11-25 user: "우리경기기록에 구체적인 데이터가 쌓이도록 … 이타도리 유지가 공격하는 턴에선 아군의
    피해가 컸다 적었다 … 우사가 턴을 잡으면 쉴드와 면역이 부여되고 … 풍오라클 같은 몬스터는 폭탄을 걸지 못하니 지금 보이는
    파워밸런스 점수가 낮아졌다"): on every new own turn data-runtime/wa-matchlog/<match>.jsonl gets a snapshot
    (allies, enemies with buffs/threat, our team seen so far) and the events since the previous own turn —
    enemy buffs gained/lost (+ which identified enemy's skill most likely gave them, which also starts that
    skill's cooldown), enemy/ally HP changes, big hits, our skills left without a sensible target, and the
    power balance (our usable kit x HP vs their threat x HP).
Never raises into the adapter: every error is logged once per kind.
"""
import json
import logging
import os
import re
import time
from pathlib import Path

from rta_local.threat import EnemyState, active_skills, knowledge, threat

LOG = logging.getLogger('swmanager')


def _plain(o):
    """json default: numpy scalars (np.bool_ from image checks, np.float64 …) and sets
    (2026-11-25: account3 'Object of type bool is not JSON serializable' dropped a match-log line)."""
    if hasattr(o, 'item'):
        return o.item()
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    return str(o)
BUFF_ROLE = {'immunity': 'immunity', 'shield': 'shield', 'invincible': 'invincible', 'defend': 'defend',
             'soul_protection': 'soul_protection', 'endure': 'endure'}
PSEUDO = {'loaded', 'second_phase'}


def _keys(names):
    """Only the engine's own status keys (lists also carry catalog names like 'Immunity')."""
    from rta_local.status_catalog import STATUS
    return sorted({n for n in names or () if n in STATUS})


def availability(allies):
    """How much of our team can act now (design 25 §14): stunned/frozen/asleep 0.3, silenced or
    provoked 0.6 (skill 1 only / forced target), else 1."""
    from rta_local.power import availability_of
    vals = [availability_of(a.get('debuffs'), a.get('status_turns')) for a in allies or ()]
    return sum(vals) / len(vals) if vals else 1.0


def usable_fraction(cid, enemies):
    """Danger-weighted share of our monster's active skills that still have a sensible enemy target
    (세아라 vs all-immune enemies: bomb 2 / detonator 3 out, only skill 1 left)."""
    from rta_local.skill_rules import rule, wasted
    from swmanager.skill_catalog import UnitState
    skills = active_skills(cid)
    if not skills:
        return 1.0
    units = [UnitState(id=e['uid'], hp=e.get('hp') or 1.0, buffs=set(e.get('buffs') or ()),
                       debuffs=set(e.get('debuffs') or ()), uid=e['uid'])
             for e in enemies if (e.get('hp') or 0) > 0]
    total = ok = 0.0
    for s in skills:
        w = max(1.0, s['danger'])
        total += w
        r = rule(cid, s['slot'])
        if not r or r.get('core') not in ('bomb', 'damage', 'control', 'debuff', 'strip') or not units:
            ok += w
        elif any(not wasted(cid, s['slot'], u) for u in units):
            ok += w
    return ok / total


def likely_source(gained, enemies):
    """Identified enemy whose skill gives the buffs that just appeared on several enemies
    (우사 3번: 면역 + 실드 to all allies). Returns (uid, cid, slot) or None."""
    kb, _, _ = knowledge()
    want = {BUFF_ROLE[b] for b in gained if b in BUFF_ROLE}
    if not want:
        return None
    best = None
    for e in enemies:
        cid = e.get('cid')
        for s in ((kb.get(str(cid)) or {}).get('skills', []) if cid else []):
            if s.get('passive'):
                continue
            hit = len(want & set(s.get('roles') or ()))
            if hit and (best is None or hit > best[0]):
                best = (hit, e['uid'], cid, s['slot'])
    return best[1:] if best else None


class ThreatPublisher:
    def __init__(self, account, root):
        self.account = account
        self.root = Path(root)
        # Replay tests drive the real adapter with ROOT as root; their matches ('…-replay') are
        # skipped in update()/finish() so they never reach the live overlay / learner files.
        self.match = None
        self.states = {}
        self.last_turn = None
        self.last_snapshot = None
        self.log_turn = None
        self.log_prev = None
        self.our_team = set()
        self.errors = set()

    # 2026-11-26 user: "화면프레임지연 경고는 조치를해야지". update()/finish() ran inside the adapter's
    # describe() on every own-turn frame (threat maths + overlay JSON + match-log writes) and pushed frames
    # past MAX_FRAME_AGE (0.25 s) -> stale_frame. They now run on one worker thread, in order; consecutive
    # updates keep only the newest (the overlay and the log want the latest view of the turn).
    def submit(self, kind, *args, **kwargs):
        import copy
        import threading
        with self.__dict__.setdefault('_jobs_lock', threading.Lock()):
            jobs = self.__dict__.setdefault('_jobs', [])
            item = (kind, copy.deepcopy(args), copy.deepcopy(kwargs))
            # Merge only a newer frame of the same match and turn: a turn change must reach update()
            # so flush() keeps that turn's best frame (ally_hp_loss).
            if (kind == 'update' and jobs and jobs[-1][0] == 'update'
                    and jobs[-1][1][:2] == item[1][:2]):
                jobs[-1] = item
            else:
                jobs.append(item)
            event = self.__dict__.setdefault('_jobs_event', threading.Event())
            event.set()
            if not getattr(self, '_worker', None):
                self._worker = threading.Thread(target=self._drain, daemon=True, name='threat-publisher-' + self.account)
                self._worker.start()

    def _drain(self):
        while True:
            self._jobs_event.wait()
            with self._jobs_lock:
                jobs, self._jobs = self._jobs, []
                self._jobs_event.clear()
            self._run(jobs)

    def _run(self, jobs):
        import threading
        with self.__dict__.setdefault('_pub_lock', threading.RLock()):
            for kind, args, kwargs in jobs:
                try:
                    getattr(self, kind)(*args, **kwargs)
                except Exception:
                    LOG.exception('%s threat publisher %s failed', self.account, kind)

    def note_enemy_skill(self, *args, **kwargs):
        """Called directly by the banner worker, which needs the returned uid. Pending updates are
        applied first (same lock, in order) so the caster is found on the latest enemy positions."""
        import threading
        with self.__dict__.setdefault('_pub_lock', threading.RLock()):
            lock = self.__dict__.get('_jobs_lock')
            if lock is not None:
                with lock:
                    jobs, self._jobs = self.__dict__.get('_jobs', []), []
                self._run(jobs)
            return self._note_enemy_skill(*args, **kwargs)

    def _state(self, uid, cid):
        st = self.states.get(uid)
        if st is None or (cid and st.cid != str(cid)):
            st = self.states[uid] = EnemyState(uid, str(cid) if cid else None)
        return st

    def update(self, match, turn, actor, targets, enemies, allies, ally_points=None, action=None, draft_cids=None):
        if 'replay' in str(match):
            return                                   # recorded-frame tests, not a live match
        try:
            if match != self.match:
                self.match, self.states, self.last_turn, self.last_snapshot = match, {}, None, None
                self.log_turn, self.log_prev, self.our_team = None, None, set()
            kb, dealers, _ = knowledge()
            our_low = sum(1 for a in allies or () if isinstance(a.get('hp'), (int, float)) and a['hp'] <= .3)
            # §15.3: our control statuses now (freeze / stun / sleep / defense break) -> the enemy whose kit
            # applies them gets a threat bonus.
            ally_statuses = {}
            for a in allies or ():
                for k in set(a.get('debuffs') or ()) & {'freeze', 'stun', 'sleep', 'defense_break'}:
                    ally_statuses[k] = ally_statuses.get(k, 0) + 1
            # 2026-11-30 17:50: several enemies without a uid on one frame all collided on the key None, so every
            # uid-less target took the LAST one's monster (희옥 17:43: three enemies named 베르데하일 at once).
            # Join by uid when there is one, else by the slot id.
            by_uid = {e.get('uid'): e for e in enemies or () if e.get('uid')}
            by_id = {e.get('id'): e for e in enemies or () if not e.get('uid') and e.get('id')}
            rows = []
            for u in targets or ():
                if u.get('side') != 'enemy':
                    continue
                e = by_uid.get(u.get('uid'), {}) if u.get('uid') else by_id.get(u.get('id'), {})
                cid = e.get('com2us_id')
                st = self._state(u.get('uid') or u.get('id'), cid)
                # 2026-11-26: one monster = one enemy. A banner-named state whose monster the frame
                # now gives to another enemy is unidentified again (cooldowns of a wrong guess dropped).
                if not cid and st.cid and st.cid in {str(x.get('com2us_id')) for x in enemies or () if x.get('com2us_id')}:
                    st = self.states[u.get('uid') or u.get('id')] = EnemyState(u.get('uid') or u.get('id'), None)
                buffs = set(e.get('buffs') or ())
                # 2026-11-26 (user: "적 전부다 20점"): an unidentified enemy is one of the drafted
                # opponents not banned and not identified yet -> their average threat, not 20.
                taken = {str(x.get('com2us_id')) for x in enemies or () if x.get('com2us_id')}
                rest = [c for c in (draft_cids or ()) if c not in taken]
                t = threat(st, hp=u.get('hp') if isinstance(u.get('hp'), (int, float)) else 1.0,
                           buffs=buffs, debuffs=e.get('debuffs') or (), our_low_hp=our_low,
                           second_form='second_phase' in buffs, turns=e.get('status_turns'),
                           draft_cids=rest or None, ally_statuses=ally_statuses)
                main = next((s for s in active_skills(cid) if s['main']), None) if cid else None
                rows.append({'uid': u.get('uid'), 'id': u.get('id'), 'point': u.get('point'), 'hp': u.get('hp'),
                             'com2us_id': cid, 'name_ko': ((kb.get(str(cid)) or {}).get('name_ko') or (kb.get(str(cid)) or {}).get('name')) if cid else None,  # 7R1X has no name_ko
                             'tier': (dealers.get(str(cid)) or {}).get('tier') if cid else None,
                             'threat': t, 'main_ready': round(st.readiness(main), 2) if main else None,
                             'ready': {str(s['slot']): round(st.readiness(s), 2) for s in active_skills(cid)
                                       if s['cooldown']} if cid else {},
                             'invincible': bool({'invincible', 'defend'} & {str(b).lower() for b in buffs})})
            self.last_rows = rows                     # enemy positions for the skill-banner owner (R1/R3)
            for rank, r in enumerate(sorted((r for r in rows if not r['invincible']), key=lambda r: -r['threat']), 1):
                r['rank'] = rank
            self._write({'account': self.account, 'match': str(match), 'turn': turn, 'actor': actor,
                         'at': time.time(), 'enemies': rows})
            self._observe(match, turn, allies, rows)
            # 2026-11-25 (peer: 0 ally_hp_loss in 18 matches): ally bars are found on some frames
            # only and were keyed by detection index. One snapshot per own turn is now written when
            # the turn ends, from the frame of that turn that saw the most units, with allies keyed
            # by screen position (formation positions do not move).
            named = [dict(a, id=self._ally_key(a, ally_points, i)) for i, a in enumerate(allies or ())]
            score = len(named) + len(rows)
            cand = getattr(self, 'turn_cand', None)
            joined = dict(by_uid); joined.update({('id', k): v for k, v in by_id.items()})
            args = (match, turn, actor, named, rows, joined, action)
            if cand and cand[0] != turn:
                self._matchlog(*cand[2])
                cand = None
            if cand is None or score > cand[1]:
                self.turn_cand = (turn, score, args)
        except Exception:
            if 'update' not in self.errors:
                self.errors.add('update')
                LOG.exception('%s threat publish failed', self.account)

    def _attribute(self, match, events):
        """2026-11-28: live damage attribution (same rule as match_review.review): our HP loss of this snapshot goes
        to the enemies seen using a skill in it; with none seen it waits one snapshot for a late banner."""
        from rta_local import threat as threat_mod
        obs = self.__dict__.get('observed')
        if not obs or obs.get('match') != match:
            obs = self.observed = {'match': match, 'dealt': {}, 'total': 0.0, 'pending': 0.0}
        loss = sum(e.get('total', 0) for e in events if e.get('kind') == 'ally_hp_loss')
        seen = [e for e in events if e.get('kind') in ('enemy_skill_seen', 'enemy_skill_inferred') and e.get('uid')]
        # 2026-11-29: an attacking skill takes the loss; passive procs / heal-shield skills only when nothing attacked.
        hitters = [e for e in seen if threat_mod.skill_deals_damage(e.get('cid'), e.get('slot'))]
        users = [e['uid'] for e in (hitters or ([] if seen else seen))]
        if users:
            part = (loss + obs['pending']) / len(users)
            for u in users:
                obs['dealt'][u] = obs['dealt'].get(u, 0.0) + part
            obs['total'] += loss + obs['pending']
            obs['pending'] = 0.0
        else:
            obs['pending'] = loss                  # an older unattributed loss is dropped (no evidence)
        if users and obs['total'] > 0:
            threat_mod.note_observed(str(match), obs['dealt'], obs['total'])

    def _note_enemy_skill(self, match, cid, slot, banner_xy, text, score):
        """Design 25 R1/R3: a skill-name banner of an opponent's skill was read on screen.
        The caster = the enemy of that monster if one is identified, else the enemy whose HP bar is
        nearest to the banner (it is then identified as that monster). Its turn ticks its other
        cooldowns, the used skill goes on its full max-level cooldown (threat drops, then rises).
        Returns the caster uid (None when no enemy position is known)."""
        if match != self.match:
            return None
        rows = getattr(self, 'last_rows', None) or []
        owner = next((r for r in rows if str(r.get('com2us_id')) == str(cid)), None)
        if owner is None:
            # a state already bound to this monster by an earlier banner read
            held = next((u for u, st in self.states.items() if st.cid == str(cid)), None)
            owner = next((r for r in rows if (r.get('uid') or r.get('id')) == held), None) if held else None
        identified = owner is not None
        if owner is None and rows:
            bx, by = banner_xy
            owner = min((r for r in rows if r.get('point') and not r.get('com2us_id')),
                        key=lambda r: abs(r['point'][0] - bx) + abs(r['point'][1] - by), default=None)
        if owner is None:
            return None
        uid = owner.get('uid') or owner.get('id')
        if not identified:
            # 2026-11-26: naming an unidentified enemy needs a clear read (>= 0.75) or two reads of
            # the same monster for that enemy; a single rough read only votes.
            votes = self.__dict__.setdefault('banner_votes', {}).setdefault((match, uid), [])
            votes.append(str(cid))
            if score < 0.75 and votes.count(str(cid)) < 2:
                self.__dict__.setdefault('pending_events', []).append(
                    {'kind': 'enemy_skill_vote', 'uid': uid, 'cid': str(cid), 'slot': slot, 'text': text, 'score': score})
                return None
        st = self._state(uid, cid)
        st.took_turn()
        st.used(slot)
        self.__dict__.setdefault('pending_events', []).append(
            {'kind': 'enemy_skill_seen', 'uid': uid, 'cid': str(cid), 'slot': slot, 'text': text,
             'score': score, 'caster_from': 'identity' if identified else 'banner_position'})
        return uid

    def flush(self):
        """Write the pending snapshot of the current own turn (match end, tests)."""
        cand = getattr(self, 'turn_cand', None)
        if cand and cand[2][0] == self.match:
            try:
                self._matchlog(*cand[2])
            except Exception:
                LOG.exception('%s snapshot flush failed', self.account)
        self.turn_cand = None

    @staticmethod
    def _ally_key(a, points, i):
        p = points[i] if points and i < len(points) and points[i] else None
        return 'ally@%d:%d' % (round(p[0] / 60), round(p[1] / 60)) if p else a.get('id')

    def finish(self, result):
        """Match result (victory / defeat) -> last line of the match log: the label the weight
        learner (tools/fit_power_weights.py) pairs with every snapshot of this match."""
        if 'replay' in str(self.match):
            return
        self.flush()                                  # the last own turn's snapshot
        try:
            if not self.match or getattr(self, 'finished', None) == self.match:
                return
            self.finished = self.match
            out = self.root / 'data-runtime' / 'wa-matchlog' / ('%s.jsonl' % re.sub(r'[^\w.-]', '_', str(self.match)))
            if not out.exists():
                return
            with open(out, 'a', encoding='utf-8') as fh:
                fh.write(json.dumps({'match': str(self.match), 'result': result, 'at': time.time(),
                                     'account': self.account, 'our_team': sorted(self.our_team)},
                                    ensure_ascii=False, default=_plain) + '\n')
            # Design 27 (user 2026-11-25): 옥절 match -> what went wrong + online corrections (background).
            from rta_local import match_review
            match_review.start(out, self.account)
        except Exception:
            if 'finish' not in self.errors:
                self.errors.add('finish')
                LOG.exception('%s match result log failed', self.account)

    def _write(self, payload):
        path = self.root / 'data-runtime' / ('wa-threat-live-%s.json' % self.account)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False, default=_plain), encoding='utf-8')
        os.replace(tmp, path)

    def _observe(self, match, turn, allies, rows):
        """D4: on a new own turn, log our HP loss since the previous own turn and who was alive."""
        snap = {'allies': [{'id': a.get('id'), 'hp': a.get('hp')} for a in allies or ()],
                'enemies': [{'uid': r['uid'], 'cid': r['com2us_id'], 'hp': r['hp']} for r in rows]}
        if turn == self.last_turn:
            self.last_snapshot = snap
            return
        prev, self.last_turn = self.last_snapshot, turn
        self.last_snapshot = snap
        if not prev:
            return
        before = {a['id']: a['hp'] for a in prev['allies'] if isinstance(a['hp'], (int, float))}
        loss = {a['id']: round(before[a['id']] - a['hp'], 3) for a in snap['allies']
                if a['id'] in before and isinstance(a['hp'], (int, float))}
        out = self.root / 'data-runtime' / 'wa-observe' / ('%s.jsonl' % time.strftime('%Y%m%d'))
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'account': self.account, 'match': str(match), 'turn': turn, 'at': time.time(),
                                 'ally_hp_loss': loss, 'ally_total_loss': round(sum(v for v in loss.values() if v > 0), 3),
                                 'enemies_before': prev['enemies'], 'enemies_after': snap['enemies']},
                                ensure_ascii=False, default=_plain) + '\n')

    def _matchlog(self, match, turn, actor, allies, rows, by_uid, action=None):
        if actor:
            self.our_team.add(str(actor))
        if turn == self.log_turn:
            return
        enemies = [{'uid': r['uid'], 'cid': r['com2us_id'], 'name_ko': r['name_ko'], 'hp': r['hp'],
                    'threat': r['threat'], 'tier': r['tier'], 'ready': r.get('ready') or {},
                    'buffs': _keys(by_uid.get(r['uid'] or ('id', r.get('id')), {}).get('buffs')),
                    'debuffs': _keys(by_uid.get(r['uid'] or ('id', r.get('id')), {}).get('debuffs')),
                    'status_turns': dict(by_uid.get(r['uid'] or ('id', r.get('id')), {}).get('status_turns') or {})} for r in rows]
        ally_rows = [{'id': a.get('id'), 'hp': a.get('hp'), 'buffs': _keys(a.get('buffs')),
                      'debuffs': _keys(a.get('debuffs')), 'status_turns': dict(a.get('status_turns') or {})}
                     for a in allies or ()]
        kit = {cid: round(usable_fraction(cid, enemies), 2) for cid in sorted(self.our_team)}
        able = availability(ally_rows)
        # Design 25 §15 power v2: statuses x turns left, enemy effective HP, our offense buffs,
        # strip / cleanse interactions; every coefficient from data-reference/power-weights.json.
        from rta_local.power import features, side_scores
        power = side_scores(ally_rows, enemies, sorted(self.our_team), kit)
        sel = (action or {}).get('selection') or {}
        focus = (action or {}).get('focus') or {}
        # 2026-11-26 (peer report): the controller keeps the previous match's selection / focus until
        # a new one is made — only values of THIS match are recorded.
        if not str(sel.get('token') or '').startswith(str(match)):
            sel = {}
        if str(focus.get('match_id')) != str(match):
            focus = {}
        our_action = {'actor': actor, 'skill_id': sel.get('skill_id'), 'slot': sel.get('slot'),
                      'target_uid': focus.get('target_uid')} if (sel or focus) else None
        snap = {'account': self.account, 'match': str(match), 'turn': turn, 'actor': actor, 'at': time.time(),
                'our_action': our_action,
                'allies': ally_rows, 'enemies': enemies, 'our_team': sorted(self.our_team),
                'our_availability': round(able, 2), 'our_kit': kit, 'power': power}
        snap['features'] = features(snap)
        prev = self.log_prev
        events = []
        if prev and prev['match'] == snap['match']:
            pe = {e['uid']: e for e in prev['enemies']}
            gained_by = {}
            for e in enemies:
                p = pe.get(e['uid'])
                if not p:
                    continue
                g = set(e['buffs']) - set(p['buffs'])
                lost = set(p['buffs']) - set(e['buffs'])
                if g:
                    events.append({'kind': 'enemy_buff_gained', 'uid': e['uid'], 'name_ko': e['name_ko'], 'buffs': sorted(g)})
                    for b in g:
                        gained_by.setdefault(b, []).append(e['uid'])
                if lost:
                    events.append({'kind': 'enemy_buff_lost', 'uid': e['uid'], 'name_ko': e['name_ko'], 'buffs': sorted(lost)})
                if (isinstance(e['hp'], (int, float)) and isinstance(p['hp'], (int, float))
                        and abs(e['hp'] - p['hp']) >= .01):
                    events.append({'kind': 'enemy_hp', 'uid': e['uid'], 'name_ko': e['name_ko'],
                                   'delta': round(e['hp'] - p['hp'], 3)})
            team_buffs = {b for b, uids in gained_by.items() if len(uids) >= 2}
            if team_buffs:
                src = likely_source(team_buffs, enemies)
                if src:
                    uid, cid, slot = src
                    st = self.states.get(uid)
                    if st:
                        st.used(slot)                      # its cooldown starts: threat drops, then rises
                    events.append({'kind': 'enemy_skill_inferred', 'uid': uid, 'cid': cid, 'slot': slot,
                                   'from_buffs': sorted(team_buffs)})
            pab = {a['id']: a for a in prev['allies']}
            for a in snap['allies']:
                p = pab.get(a['id'])
                if not p:
                    continue
                got = set(a['debuffs']) - set(p.get('debuffs') or ())
                gb = set(a['buffs']) - set(p.get('buffs') or ())
                if got:
                    events.append({'kind': 'ally_debuff_gained', 'id': a['id'], 'debuffs': sorted(got)})
                if gb:
                    events.append({'kind': 'ally_buff_gained', 'id': a['id'], 'buffs': sorted(gb)})
            pa = {a['id']: a['hp'] for a in prev['allies'] if isinstance(a.get('hp'), (int, float))}
            loss = {a['id']: round(pa[a['id']] - a['hp'], 3) for a in snap['allies']
                    if a['id'] in pa and isinstance(a.get('hp'), (int, float))}
            total = round(sum(v for v in loss.values() if v > 0), 3)
            if total > 0:
                events.append({'kind': 'ally_hp_loss', 'total': total, 'per_ally': loss,
                               'big_hit': max(loss.values()) >= .3,
                               'dealers_alive': [e['name_ko'] or e['uid'] for e in enemies
                                                 if e['tier'] in ('D1', 'D2') and (e['hp'] or 0) > 0]})
            drop = [c for c, v in kit.items() if v < prev.get('our_kit', {}).get(c, 1.0)]
            if drop:
                events.append({'kind': 'our_kit_blocked', 'monsters': drop,
                               'reason': 'enemy states (immunity/invincible) leave no valid target for skills'})
            events.append({'kind': 'power_change', 'from': prev['power'], 'to': snap['power']})
        events += self.__dict__.pop('pending_events', [])
        snap['events'] = events
        try:
            self._attribute(match, events)
        except Exception:
            if 'attribute' not in self.errors:
                self.errors.add('attribute')
                LOG.exception('%s observed damage failed', self.account)
        self.log_turn, self.log_prev = turn, snap
        out = self.root / 'data-runtime' / 'wa-matchlog' / ('%s.jsonl' % re.sub(r'[^\w.-]', '_', str(match)))
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(snap, ensure_ascii=False, default=_plain) + '\n')
