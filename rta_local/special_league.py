"""Design 43: Special League 20-star draft engine.

A copy of the World Arena engine by subclassing: rta_local/policy.py (DraftPolicy, LocalController) is not changed;
battle, ban, leader and recognition stay shared. Only the pick ranking knows the star budget:

- natural star grade per monster (data-reference/special-league/natural-stars.json, overrides in rules.json;
  unknown = 5, so an unknown monster can never push a team over the budget),
- a candidate is legal only if the stars already used + its stars + the cheapest way to fill the remaining picks
  from our pool fit in the budget (20 over 5 picks),
- score = World Arena individual score (+ S35 SL statistics) + 0.8 x the best team the remaining stars can still
  buy (knapsack) + a small bonus for the World Arena team-aware order.
Enabled only by manager-config.json {"special_league": {"enabled": true}} (rta_local/runner.install_local_policy).
"""
import json
import logging
import math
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


@lru_cache(maxsize=1)
def sl_stats():
    try:
        return json.loads((DATA / 's35sl-lucksack.json').read_text(encoding='utf-8')).get('monsters', {})
    except (OSError, ValueError):
        return {}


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
    LOOKAHEAD = .8         # value of what the remaining stars can still buy
    BASE_RANK_BONUS = 8    # World Arena team-aware order: first +8 ... last 0

    def __init__(self, planner, stats=None):
        super().__init__(planner, stats)
        self.budget = StarBudget()
        self.sl_pool = None    # set by SpecialLeagueController per pick turn: every pickable favorite
        self.sl_last = {}

    def sl_prior(self, identity):
        row = sl_stats().get(str(identity))
        if not row:
            return 0.0
        n = row['picks']
        delta = (row['win_rate'] - .5) * n / (n + self.SL_WR_PRIOR)
        return 100 * self.DATA_WEIGHT * delta + self.SL_PICK_WEIGHT * row['pick_rate']

    def individual_terms(self, identity, own, account, opponents, counts=None, already=None, pressure=None):
        t = super().individual_terms(identity, own, account, opponents, counts, already, pressure)
        t['sl_prior'] = self.sl_prior(identity)
        return t

    def pick_order(self, available, own, account=None, opponents=(), picks_left=1):
        base = list(super().pick_order(available, own, account, opponents, picks_left))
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
                                        'sl_prior': round(self.sl_prior(c), 1)} for c in order[:8]],
                        'no_legal_pick': not chosen}
        if not chosen:
            LOG.error('special league: no pick fits %d/%d stars with %d slots left (own %s); cheapest first',
                      used, self.budget.budget, slots, list(own))
        return order


class SpecialLeagueController(LocalController):
    """World Arena controller with the 20-star pick ranking and a confirm guard."""

    def prepare_policy(self):
        if not hasattr(self, 'draft_policy'):
            self.draft_policy = SpecialLeaguePolicy(self.planner)
        super().prepare_policy()

    def plan(self, frame, now):
        if not hasattr(self, 'draft_policy'):
            self.draft_policy = SpecialLeaguePolicy(self.planner)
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


def enabled(cfg):
    return ((cfg or {}).get('special_league') or {}).get('enabled') is True


def controller_class_for(cfg, account=None):
    """manager-config.json {"special_league": {"enabled": true}} -> the 20-star engine, else World Arena's."""
    if enabled(cfg):
        LOG.info('%s special league 20-star draft engine installed (budget %d over %d picks)',
                 account, rules()['budget'], rules()['picks'])
        return SpecialLeagueController
    return LocalController
