"""Design 43: Special League 20-star draft engine.

A copy of the World Arena engine by subclassing: rta_local/policy.py (DraftPolicy, LocalController) is not changed;
battle, ban, leader and recognition stay shared. Only the pick ranking knows the star budget:

- natural star grade per monster (data-reference/special-league/natural-stars.json, overrides in rules.json;
  unknown = 5, so an unknown monster can never push a team over the budget),
- a candidate is legal only if the stars already used + its stars + the cheapest way to fill the remaining picks
  from our pool fit in the budget (20 over 5 picks),
- score = World Arena individual score (+ S35 SL statistics + pair synergy with our picks) + 0.8 x the best team
  the remaining stars can still buy (knapsack) + a small bonus for the World Arena team-aware order.
Enabled only by manager-config.json "special_league" (rta_local/runner.install_local_policy), design 43 §7:
  {"enabled": true}                                         -> always on
  {"enabled": true, "from": "2026-12-22 00:00", "until": "2027-01-05 00:00"}  -> on inside the window (KST), so the
                                                               manager can be set up before and needs no restart
  {"enabled": "auto"}                                       -> on while the World Arena lobby showed 'SPECIAL LEAGUE'
                                                               in the last 36 h (swmanager/world_arena_live lobby watch)
  {"enabled": false}                                        -> never, not even by the dashboard button
Dashboard button (design 43 §8): '스페셜 리그 시작' turns one account on (data-runtime/special-league/manual.json), switches
its running controller in place (switch_controller) and starts the World Arena batch; '스페셜 리그 끄기' turns it off.
The mode changes only between matches (a draft in progress keeps the mode it started with).
Outside its window the controller drafts exactly like World Arena.
"""
import json
import logging
import math
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from .policy import DraftPolicy, LocalController, write_draft_reason

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data-reference' / 'special-league'
LOG = logging.getLogger('swmanager')
UNKNOWN_STARS = 5


@lru_cache(maxsize=1)
def rules():
    try:
        data = json.loads((DATA / 'rules.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    return {'rule': data.get('rule', '20star'), 'budget': int(data.get('budget', 20)),
            'picks': int(data.get('picks', 5)),
            'overrides': {str(k): int(v) for k, v in (data.get('overrides') or {}).items()}}


@lru_cache(maxsize=1)
def star_table():
    try:
        return {str(k): int(v) for k, v in
                json.loads((DATA / 'natural-stars.json').read_text(encoding='utf-8'))['stars'].items()}
    except (OSError, ValueError, KeyError):
        LOG.error('special league natural-stars.json unreadable; every monster counts as 5 stars')
        return {}


_warned = set()


def stars(identity):
    """Natural star grade (evolution/awakening never counts). Unknown -> 5 (never over budget)."""
    key = str(identity)
    value = rules()['overrides'].get(key, star_table().get(key))
    if value is None:
        if key not in _warned:
            _warned.add(key)
            LOG.warning('special league: natural stars unknown for %s; counted as %d', key, UNKNOWN_STARS)
        return UNKNOWN_STARS
    return value


STATS_FILE = 's35sl-lucksack.json'
PAIRS_FILE = 's35sl-duo.json'


@lru_cache(maxsize=1)
def _stats_doc():
    try:
        return json.loads((DATA / STATS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def sl_stats():
    return _stats_doc().get('monsters', {})


def canonical(identity):
    """Collab/renamed twin -> the id the statistics are keyed by (Tetsuya 31112 -> Megumi 30512)."""
    key = str(identity)
    return (_stats_doc().get('aliases') or {}).get(key, key)


def stat_row(identity):
    return sl_stats().get(canonical(identity))


@lru_cache(maxsize=1)
def sl_pairs():
    """Same-team pairs of the 20-star league: {'a|b' (sorted ids): {'picks', 'win_rate'}}."""
    try:
        return json.loads((DATA / PAIRS_FILE).read_text(encoding='utf-8')).get('pairs', {})
    except (OSError, ValueError):
        return {}


def pair_row(a, b):
    x, y = sorted((canonical(a), canonical(b)))
    return sl_pairs().get('%s|%s' % (x, y))


class StarBudget:
    def __init__(self, budget=None, picks=None):
        r = rules()
        self.budget = r['budget'] if budget is None else budget
        self.picks = r['picks'] if picks is None else picks

    @staticmethod
    def used(ids):
        return sum(stars(i) for i in ids)

    @staticmethod
    def min_fill(pool, k):
        """Fewest stars that fill k more picks from pool; None when the pool is too small."""
        if k <= 0:
            return 0
        values = sorted(stars(i) for i in set(pool))
        return sum(values[:k]) if len(values) >= k else None

    def feasible(self, own, candidate, pool, slots_after):
        """own + candidate + the cheapest slots_after others from pool fit in the budget."""
        fill = self.min_fill([i for i in pool if i != candidate and i not in own], slots_after)
        return fill is not None and self.used(own) + stars(candidate) + fill <= self.budget

    def state(self, own, tentative, pool):
        chosen = list(own) + [i for i in tentative if i not in own]
        slots = self.picks - len(chosen)
        used = self.used(chosen)
        fill = self.min_fill([i for i in pool if i not in chosen], slots)
        return {'used': used, 'budget': self.budget, 'left': self.budget - used, 'slots': slots,
                'min_fill': fill, 'ok': fill is not None and used + fill <= self.budget}


def best_fill(values, pool, k, budget):
    """Highest sum of values over exactly k distinct pool monsters whose stars fit in budget; None if impossible."""
    if k <= 0:
        return 0.0 if budget >= 0 else None
    if budget < 0:
        return None
    neg = -math.inf
    dp = [[neg] * (budget + 1) for _ in range(k + 1)]
    dp[0][0] = 0.0
    for identity in dict.fromkeys(pool):
        s, v = stars(identity), values[identity]
        for j in range(min(k, len(dp) - 1), 0, -1):
            row, prev = dp[j], dp[j - 1]
            for b in range(budget, s - 1, -1):
                if prev[b - s] > neg and prev[b - s] + v > row[b]:
                    row[b] = prev[b - s] + v
    best = max(dp[k])
    return None if best == neg else best


class SpecialLeaguePolicy(DraftPolicy):
    SL_WR_PRIOR = 200      # pseudo-games toward 50 % (rows have 3,000-87,000 picks)
    SL_PICK_WEIGHT = 20    # x pick rate (Eshir 2A 75 % -> +15)
    SL_PAIR_PRIOR = 400    # pseudo-games toward 'no synergy' (pairs listed from ~200 picks)
    LOOKAHEAD = .8         # value of what the remaining stars can still buy
    BASE_RANK_BONUS = 8    # World Arena team-aware order: first +8 ... last 0

    def __init__(self, planner, stats=None):
        super().__init__(planner, stats)
        self.budget = StarBudget()
        self.sl_pool = None    # set by SpecialLeagueController per pick turn: every pickable favorite
        self.sl_last = {}
        self.active = True     # False outside the league window: plain World Arena drafting

    def sl_prior(self, identity):
        row = stat_row(identity)
        if not row:
            return 0.0
        n = row['picks']
        delta = (row['win_rate'] - .5) * n / (n + self.SL_WR_PRIOR)
        return 100 * self.DATA_WEIGHT * delta + self.SL_PICK_WEIGHT * row['pick_rate']

    def sl_synergy(self, identity, own):
        """Design 43 §7: how much better the S35 20-star league won with this monster next to each of our picks than
        the two monsters' own win rates predict (shrunk toward 0 for rare pairs). Sisroo+Eshir 56.7 % over
        16,173 picks against 55.5/52.6 -> about +6.5."""
        total = 0.0
        a = stat_row(identity)
        for other in own:
            if str(other) == str(identity):
                continue
            row = pair_row(identity, other)
            if not row:
                continue
            b = stat_row(other)
            expected = ((a['win_rate'] if a else .5) + (b['win_rate'] if b else .5)) / 2
            n = row['picks']
            total += 100 * self.DATA_WEIGHT * (row['win_rate'] - expected) * n / (n + self.SL_PAIR_PRIOR)
        return total

    def individual_terms(self, identity, own, account, opponents, counts=None, already=None, pressure=None):
        t = super().individual_terms(identity, own, account, opponents, counts, already, pressure)
        if self.active:
            t['sl_prior'] = self.sl_prior(identity)
            t['sl_synergy'] = self.sl_synergy(identity, own)
        return t

    def pick_order(self, available, own, account=None, opponents=(), picks_left=1):
        base = list(super().pick_order(available, own, account, opponents, picks_left))
        if not self.active:
            self.sl_last = {}
            return base
        own = tuple(own)
        slots = self.budget.picks - len(own)
        if slots <= 0 or not base:
            return base
        pool = list(dict.fromkeys([*(self.sl_pool if self.sl_pool is not None else ()), *available, *base]))
        pool = [i for i in pool if i not in own and i in self.own]
        values = {i: self.individual(i, own, account, tuple(opponents)) for i in pool}
        used = self.budget.used(own)
        rank_bonus = {i: self.BASE_RANK_BONUS * (1 - n / len(base)) for n, i in enumerate(base)}

        def score(candidate, taken, used_now, slots_now):
            rest = [i for i in pool if i != candidate and i not in taken]
            fill = best_fill(values, rest, slots_now - 1, self.budget.budget - used_now - stars(candidate))
            if fill is None:
                return None
            return values[candidate] + self.LOOKAHEAD * fill + rank_bonus.get(candidate, 0)

        chosen, used_now, slots_now = [], used, slots
        for _ in range(max(1, min(picks_left, slots))):
            scored = {c: score(c, chosen, used_now, slots_now) for c in base if c not in chosen}
            legal = {c: v for c, v in scored.items() if v is not None}
            if not legal:
                break
            best = max(legal, key=lambda c: (legal[c], -base.index(c)))
            chosen.append(best)
            used_now += stars(best)
            slots_now -= 1
        first = {c: score(c, (), used, slots) for c in base}
        legal = [c for c in base if first[c] is not None and c not in chosen]
        legal.sort(key=lambda c: -first[c])
        illegal = sorted((c for c in base if first[c] is None and c not in chosen),
                         key=lambda c: (stars(c), base.index(c)))
        order = chosen + legal + illegal
        self.sl_last = {'own': list(own), 'used': used, 'budget': self.budget.budget, 'slots': slots,
                        'picks_left': picks_left, 'chosen': chosen,
                        'candidates': [{'id': c, 'stars': stars(c), 'score': None if first[c] is None
                                        else round(first[c], 1), 'individual': round(values.get(c, 0), 1),
                                        'sl_prior': round(self.sl_prior(c), 1),
                                        'sl_synergy': round(self.sl_synergy(c, own), 1)} for c in order[:8]],
                        'no_legal_pick': not chosen}
        if not chosen:
            LOG.error('special league: no pick fits %d/%d stars with %d slots left (own %s); cheapest first',
                      used, self.budget.budget, slots, list(own))
        return order


class SpecialLeagueController(LocalController):
    """World Arena controller with the 20-star pick ranking and a confirm guard."""
    ACTIVE_RECHECK = 60     # seconds between window checks

    def prepare_policy(self):
        if not hasattr(self, 'draft_policy'):
            self.draft_policy = SpecialLeaguePolicy(self.planner)
        super().prepare_policy()

    def sl_active(self):
        """Is the 20-star rule on now? Re-read every ACTIVE_RECHECK s (at once after a dashboard button); a change is
        logged once."""
        now = time.monotonic()
        cached = self.__dict__.get('_sl_active')
        if cached is not None and now - cached[0] < self.ACTIVE_RECHECK and cached[2] == MANUAL_EPOCH[0]:
            return cached[1]
        on, why = active(SECTIONS.get(self.account, SECTIONS.get(None, {'enabled': True})), account=self.account)
        if cached is None or cached[1] != on:
            LOG.info('%s 스페셜 리그 20성 규칙 %s (%s)', self.account, '켜짐' if on else '꺼짐 · 월드아레나와 같게 드래프트', why)
        self._sl_active = (now, on, MANUAL_EPOCH[0])
        return on

    def match_mode(self, frame):
        """The rule for this frame's match: decided once per match, so a switch never changes a draft midway."""
        match = frame.get('match_id')
        if match and self.__dict__.get('_sl_match') == match:
            return self._sl_on
        on = self.sl_active()
        if match:
            self._sl_match, self._sl_on = match, on
        return on

    def plan(self, frame, now):
        if not hasattr(self, 'draft_policy'):
            self.draft_policy = SpecialLeaguePolicy(self.planner)
        on = self.match_mode(frame)
        self.draft_policy.active = on
        if not on:
            return super().plan(frame, now)
        if frame.get('stage') == 'pick' and frame.get('verified') is True and frame.get('account') == self.account:
            frame = dict(frame)
            own = list(frame.get('own') or [])
            tentative = [i for i in frame.get('tentative') or [] if i in self.favorites and i not in own]
            opponents = {str(v) for v in (frame.get('monster_ids') or {}).values()}
            taken = opponents if self.account == 'account2' else set()
            hold = self.pick_hold()
            pool = [i for i in self.favorites if i not in own and i not in taken and i not in hold]
            self.draft_policy.sl_pool = pool
            state = self.draft_policy.budget.state(own, tentative, pool)
            key = (frame.get('match_id'), frame.get('stage_id'))
            if getattr(self, '_sl_logged', None) != key:
                self._sl_logged = key
                LOG.info('%s 20성 픽: 사용 %d/%d · 이번 %s픽 · 남은 슬롯 %d · 최소채움 %s · 우리 %s',
                         self.account, state['used'], state['budget'], frame.get('pick_count'), state['slots'],
                         state['min_fill'], ['%s(%d)' % (i, stars(i)) for i in own + tentative])
            if tentative and not state['ok'] and frame.get('confirm_enabled') is True:
                # A selected set that cannot finish within 20 stars (a misread tile) is never confirmed.
                LOG.warning('%s 20성 픽: 골라 둔 %s로는 예산 안에 못 끝냄(사용 %d, 최소채움 %s) · 확정 안 함',
                            self.account, tentative, state['used'], state['min_fill'])
                frame['confirm_enabled'] = False
        action = super().plan(frame, now)
        if (action is not None and action.kind == 'pick' and frame.get('stage') == 'pick'
                and getattr(self.draft_policy, 'sl_last', None)):
            try:
                write_draft_reason(self.account, {'kind': 'sl_pick', 'match_id': frame.get('match_id'),
                                                  'stage_id': frame.get('stage_id'), 'picked': action.value,
                                                  'picked_stars': stars(action.value), **self.draft_policy.sl_last})
            except Exception:
                LOG.exception('%s special league reason write failed', self.account)
        return action


SEEN_FILE = ROOT / 'data-runtime' / 'special-league' / 'lobby-seen.json'
MANUAL_FILE = ROOT / 'data-runtime' / 'special-league' / 'manual.json'
AUTO_HOURS = 36
SECTIONS = {}      # account -> manager-config "special_league" section, set when the controller is installed
MANUAL_EPOCH = [0]  # bumped by set_manual(): controllers re-check at once instead of after ACTIVE_RECHECK


def manual_state(path=None):
    try:
        data = json.loads(Path(path or MANUAL_FILE).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def manual_on(account, path=None):
    row = manual_state(path).get(str(account)) or {}
    return row.get('on') is True


def set_manual(account, on, path=None):
    """Dashboard button: turn the 20-star rule on/off for one account (kept across restarts)."""
    target = Path(path or MANUAL_FILE)
    data = manual_state(target)
    data[str(account)] = {'on': bool(on), 'at': datetime.now().isoformat(timespec='seconds')}
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(target)
    MANUAL_EPOCH[0] += 1
    LOG.info('%s 스페셜 리그 20성 규칙 관리자 버튼으로 %s', account, '켬' if on else '끔')
    return data[str(account)]


def team_possible(favorites, budget=None, picks=None):
    """(ok, cheapest five) — can these favorites make any legal 20-star team at all?"""
    b = StarBudget(budget, picks)
    fill = b.min_fill([str(i) for i in favorites], b.picks)
    return (fill is not None and fill <= b.budget), fill


def switch_controller(controller, on, path=None, section=None):
    """Turn one account's rule on/off now, without a restart. A plain World Arena controller becomes the 20-star one
    in place (same object: runtime and adapter keep their reference); the match in progress, if any, keeps its mode."""
    set_manual(controller.account, on, path)
    # Installed by the button, not by the config: only the button (and an explicit config section) decides.
    SECTIONS.setdefault(controller.account, dict(section or {}))
    if on and not isinstance(controller, SpecialLeagueController):
        pending = ((getattr(controller, 'budget', None) and controller.budget.data.get('pending')) or {}).get('id')
        controller.__class__ = SpecialLeagueController
        controller.draft_policy = SpecialLeaguePolicy(controller.planner)
        controller.draft_policy.active = False
        if pending:
            controller._sl_match, controller._sl_on = pending, False
    if isinstance(controller, SpecialLeagueController):
        controller.__dict__.pop('_sl_active', None)
    return controller


def _when(text):
    try:
        return datetime.strptime(str(text).strip()[:16].replace('T', ' '), '%Y-%m-%d %H:%M')
    except ValueError:
        return datetime.strptime(str(text).strip()[:10], '%Y-%m-%d')


def lobby_seen(path=None):
    """Unix time the World Arena lobby last showed the Special League (swmanager/world_arena_live), or None."""
    try:
        return float(json.loads(Path(path or SEEN_FILE).read_text(encoding='utf-8'))['seen_at'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def active(section, now=None, seen_path=None, account=None, manual_path=None):
    """(on, reason) for one "special_league" section (+ the account's dashboard button). now = naive local (KST)
    datetime, for tests."""
    section = section or {}
    mode = section.get('enabled')
    now = now or datetime.now()
    if mode is False:
        return False, 'enabled: false (버튼도 무시)'
    if account is not None and manual_on(account, manual_path):
        return True, '관리자 버튼'
    if mode == 'auto':
        seen = lobby_seen(seen_path)
        if seen is None:
            return False, 'auto: 로비에서 스페셜 리그를 아직 못 봄'
        age = (now.timestamp() - seen) / 3600
        return (age <= AUTO_HOURS), 'auto: 로비 확인 %.1f시간 전' % age
    if mode is not True:
        return False, 'enabled 아님'
    try:
        start = _when(section['from']) if section.get('from') else None
        end = _when(section['until']) if section.get('until') else None
    except ValueError:
        LOG.error('special league: from/until unreadable %r; rule stays off', section)
        return False, '기간 형식 오류'
    if start and now < start:
        return False, '시작 전 (%s)' % start
    if end and now >= end:
        return False, '종료 (%s)' % end
    return True, ('기간 %s ~ %s' % (start, end)) if (start or end) else '항상'


def enabled(cfg):
    """The 20-star controller is installed (it may still wait for its window or for the lobby)."""
    section = (cfg or {}).get('special_league') or {}
    mode = section.get('enabled')
    if mode == 'auto':
        return True
    if mode is not True:
        return False
    try:
        return not (section.get('until') and datetime.now() >= _when(section['until']))
    except ValueError:
        return False


def controller_class_for(cfg, account=None):
    """manager-config.json "special_league" (see module doc) or the account's dashboard button -> the 20-star
    engine, else World Arena's."""
    section = (cfg or {}).get('special_league') or {}
    if enabled(cfg) or (section.get('enabled') is not False and account is not None and manual_on(account)):
        section = dict((cfg or {}).get('special_league') or {})
        SECTIONS[account] = section
        LOG.info('%s special league 20-star draft engine installed (budget %d over %d picks; %s)',
                 account, rules()['budget'], rules()['picks'], active(section)[1])
        return SpecialLeagueController
    return LocalController
