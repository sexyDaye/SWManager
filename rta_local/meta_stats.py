"""Observed RTA statistics for drafting (read-only, offline files).

Sources
- data-reference/lucksack-s39/stats.json: Lucksack season 39, Guardian (All).
  Built by tools/build_meta_stats.py from the raw API capture.
- data-runtime/world-arena-own-stats.json: our own results per account/monster.
  Built by tools/analyze_world_arena.py --own-stats.

All values are returned as win-rate deltas (0.01 = 1 percentage point) and are
shrunk toward zero for small samples, so a rare pairing cannot dominate.
"""
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 2026-12-02 design 34: fresh capture (314 monsters x Punisher 2+3 / Guardian, summary + top-100 matchups) — matchup
# pairs with data 30-65% -> 69-76%; replay AUC of matchup+synergy 0.565 -> 0.594, 옥절 0.653 -> 0.685.
META_PATH = ROOT / 'data-reference/lucksack-s39-p23-20261202/stats.json'
FALLBACK_PATH = ROOT / 'data-reference/lucksack-s39-g-20261202/stats.json'
OWN_PATH = ROOT / 'data-runtime/world-arena-own-stats.json'


def _load(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


class MetaStats:
    MATCHUP_PRIOR = 1500   # games; Guardian matchups have thousands of games
    SUMMARY_PRIOR = 3000
    OWN_PRIOR = 30         # our own history is small and build-specific
    # Guardian win rates sit near 50% for every monster (skill-balanced), so
    # how often top players pick a monster is the clearer strength signal.
    POPULARITY_SPAN = .04  # +-4 points at 5x above/below a 5% pick rate

    def __init__(self, meta=None, own=None, fallback=None):
        if meta is None:
            meta = _load(META_PATH)
            if fallback is None and FALLBACK_PATH.exists():
                fallback = MetaStats(meta=_load(FALLBACK_PATH), own={})
        self.fallback = fallback      # a pair / monster missing here is read from the other rank group
        own = _load(OWN_PATH) if own is None else own
        self.summary = meta.get('summary', {})
        self.against = meta.get('against', {})
        self.with_ = meta.get('with', {})
        self.own = own.get('accounts', {})
        self.available = bool(self.summary)

    @staticmethod
    def shrink(rate, games, prior):
        if rate is None or not games:
            return 0.0
        return (rate - .5) * games / (games + prior)

    def base(self, x):
        s = self.summary.get(str(x))
        if not s and self.fallback is not None:
            return self.fallback.base(x)
        return self.shrink(s['win_rate'], s['picks'], self.SUMMARY_PRIOR) if s else 0.0

    def popularity(self, x):
        """+-POPULARITY_SPAN by log pick rate around 5%; unseen at Guardian = minimum."""
        import math
        if not self.available:
            return 0.0
        s = self.summary.get(str(x))
        rate = s['pick_rate'] if s else 0.0
        if rate <= 0:
            return -self.POPULARITY_SPAN
        scaled = math.log(rate / .05) / math.log(5)
        return self.POPULARITY_SPAN * max(-1.0, min(1.0, scaled))

    def win_rate(self, x):
        s = self.summary.get(str(x))
        return s['win_rate'] if s else None

    def lead_rate(self, x):
        s = self.summary.get(str(x))
        return s['lead_rate'] if s else None

    def vs(self, x, y):
        """x's win-rate delta when the opponent fields y (needs x's capture)."""
        rec = self.against.get(str(x), {}).get(str(y))
        if rec:
            return self.shrink(rec[1], rec[0], self.MATCHUP_PRIOR)
        rec = self.against.get(str(y), {}).get(str(x))
        if rec:  # Mirror: y's result against x.
            return -self.shrink(rec[1], rec[0], self.MATCHUP_PRIOR)
        if self.fallback is not None:
            return self.fallback.vs(x, y)
        return 0.0

    def synergy(self, x, y):
        """Pair delta beyond the two monsters' own averages."""
        rec = self.with_.get(str(x), {}).get(str(y)) or self.with_.get(str(y), {}).get(str(x))
        if not rec:
            return self.fallback.synergy(x, y) if self.fallback is not None else 0.0
        wx, wy = self.win_rate(x), self.win_rate(y)
        baseline = ((wx if wx is not None else .5) + (wy if wy is not None else .5)) / 2
        return self.shrink(rec[1] - baseline + .5, rec[0], self.MATCHUP_PRIOR)

    @staticmethod
    def outcome_account(account):
        """User 2026-11-25: win/loss history comes only from 옥절 (account2); 다에·희옥 share it."""
        from .weights import outcome_accounts
        accounts = outcome_accounts()
        return account if account in accounts else (accounts[0] if accounts else None)

    def own_mean(self, account, kind='monsters'):
        account = self.outcome_account(account)
        rows = self.own.get(account or '', {}).get(kind, {}).values()
        games = sum(g for g, _ in rows)
        return sum(w for _, w in rows) / games if games else .5

    def own_delta(self, account, x, kind='monsters'):
        """Our result with x relative to this account's own average (not 50%).
        Only the outcome account's (옥절) results count, whichever account asks (user 2026-11-25)."""
        account = self.outcome_account(account)
        rec = self.own.get(account or '', {}).get(kind, {}).get(str(x))
        if not rec:
            return 0.0
        games, wins = rec
        return (wins - self.own_mean(account, kind) * games) / (games + self.OWN_PRIOR)

    def own_leader_delta(self, account, x):
        return self.own_delta(account, x, 'leaders')

    def own_enemy_delta(self, account, x):
        """2026-12-04: 옥절's result when opponent monster x stayed in the enemy team (after our ban), relative to
        its own average and shrunk by OWN_PRIOR. Negative = we lose more when x is left (안젤라 3/21)."""
        return self.own_delta(account, x, 'enemies')

    OWN_VS_PRIOR = 20
    OWN_VS_CAP = .02

    def own_vs_delta(self, account, x, e):
        """2026-12-07 (user "적 조합과 내조합을 고려해서 점수를 매기고 … 응 넣어"): 옥절's result with our x against
        opponent e, beyond what x's own record already says: (wins - games * (mean + own_delta(x))) / (games + 20),
        capped at +-0.02 so one pair (2-game pairs reach the cap) cannot lead a pick. Time-split check on 옥절
        matches.csv (7-day window, cuts 12-01..12-06): AUC 0.563 -> 0.587 (cap .03 the same, cap .02 steadier and
        half the pick changes); combos (x,y) and stronger shrinkage (40/60) gave no extra. docs/okjeol/punisher3-goal-20261206.md 1-6."""
        account = self.outcome_account(account)
        rec = self.own.get(account or '', {}).get('vs', {}).get(f'{x}|{e}')
        if not rec:
            return 0.0
        games, wins = rec
        expected = self.own_mean(account) + self.own_delta(account, x)
        value = (wins - expected * games) / (games + self.OWN_VS_PRIOR)
        return max(-self.OWN_VS_CAP, min(self.OWN_VS_CAP, value))

    def pick_delta(self, x, own=(), opponents=(), account=None):
        """Sum of observed deltas for adding x to `own` against `opponents`."""
        value = self.base(x) + self.popularity(x)
        value += sum(self.vs(x, e) for e in opponents)
        value += sum(self.synergy(x, o) for o in own)
        return value

    def opener_safety(self, x, top=30):
        """Pick-rate weighted vs() against the `top` most picked monsters (2026-11-25).

        An opening pick is seen by the opponent before any of theirs; a monster that is
        hard to counter by the common picks is the safer opener. account2 opened with
        Vanessa in every first-pick match (11-24: 2/13); her value here is the lowest."""
        cache = self.__dict__.setdefault('_opener_cache', {})
        if x in cache:
            return cache[x]
        observed = bracket_opponents()
        if observed:
            # 2026-11-29 (user: 다에·희옥에서 추출할 데이터): the opponents all three accounts actually met
            # (draft-reasons, last 7 days) replace the global top picks as the opener's likely counters.
            # Opponent picks do not depend on our runes, so every account's drafts count.
            rows = [(self.vs(x, e), n) for e, n in observed[:top] if e != str(x)]
        else:
            picks = sorted(self.summary.items(), key=lambda kv: -kv[1].get('pick_rate', 0))[:top]
            rows = [(self.vs(x, e), s['pick_rate']) for e, s in picks if e != str(x)]
        weight = sum(w for _, w in rows)
        cache[x] = sum(v * w for v, w in rows) / weight if weight else 0.0
        return cache[x]

    def threat(self, enemy, own=()):
        """How much worse our current team does when `enemy` is fielded."""
        value = -sum(self.vs(o, enemy) for o in own)
        s = self.summary.get(str(enemy))
        if s:
            value += self.shrink(s['win_rate'], s['picks'], self.SUMMARY_PRIOR)
        return value


_BRACKET = {'at': 0.0, 'rows': []}


def bracket_opponents(min_matches=100, days=7):
    """[(com2us_id, matches)] of opponent picks seen by all accounts in the last `days` (ban-stage records carry the
    five opponent ids). Refreshed hourly; [] below `min_matches` matches (then the Lucksack top picks are used)."""
    import ast, glob, time
    from datetime import datetime, timedelta
    if time.time() - _BRACKET['at'] < 3600:
        return _BRACKET['rows']
    since = (datetime.now() - timedelta(days=days)).strftime('%Y%m%d')
    seen = {}
    for f in sorted(glob.glob(str(ROOT / 'data-runtime/draft-reasons/*.jsonl'))):
        if Path(f).stem < since:
            continue
        try:
            lines = Path(f).read_text(encoding='utf-8').splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get('kind') != 'ban' or not d.get('match_id') or d['match_id'] in seen:
                continue
            slots = d.get('slots')
            if isinstance(slots, str):
                try:
                    slots = ast.literal_eval(slots)
                except (ValueError, SyntaxError):
                    slots = []
            ids = {str(x.get('id')) for x in slots or [] if isinstance(x, dict) and x.get('id')}
            if len(ids) >= 4:
                seen[d['match_id']] = ids
    from collections import Counter
    counts = Counter(c for ids in seen.values() for c in ids)
    _BRACKET.update(at=time.time(), rows=counts.most_common() if len(seen) >= min_matches else [])
    return _BRACKET['rows']


@lru_cache(maxsize=1)
def default_stats():
    return MetaStats()


# 2026-11-24 user ("옥절계정은 고정픽 제외하고 옥3을 목표로", 옥3 = 심판자 3): account 2 drafts
# with the bracket it is climbing to — season 39 rank group 103 (Punisher 2+3), captured
# 2026-11-24 (docs/design/23-okjeol-ok3.md). Other accounts keep the Guardian (All) capture.
ACCOUNT_META = {'account2': ROOT / 'data-reference/lucksack-s39-p23-20261202/stats.json'}


@lru_cache(maxsize=8)
def _account_meta(account):
    meta = _load(ACCOUNT_META[account])
    fallback = MetaStats(meta=_load(FALLBACK_PATH), own={}) if FALLBACK_PATH.exists() else None
    return MetaStats(meta=meta, own={}, fallback=fallback) if meta.get('summary') else None


def account_stats(account):
    """Meta statistics for one account; our own results are always the shared, refreshed set."""
    base = default_stats()
    stats = _account_meta(account) if account in ACCOUNT_META else None
    if stats is None:
        return base
    stats.own = base.own
    return stats


OWN_REFRESH_SECONDS = 20 * 3600
OWN_WINDOW_DAYS = 7


def refresh_own_stats(force=False):
    """2026-11-13: rebuild our per-account results (last 7 days) once a day.

    The file was last built 2026-11-09 and did not contain account3 at all, so
    its own weak picks/leaders (e.g. 4/22 wins) never lowered their ranking.
    The cached MetaStats used by every DraftPolicy is updated in place."""
    import importlib.util, logging, time
    from datetime import datetime, timedelta
    log = logging.getLogger('rta_local')
    try:
        age = time.time() - OWN_PATH.stat().st_mtime
    except OSError:
        age = float('inf')
    if not force and age < OWN_REFRESH_SECONDS:
        return False
    spec = importlib.util.spec_from_file_location('analyze_world_arena', ROOT / 'tools/analyze_world_arena.py')
    tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)
    _, matches = tool.main()
    since = (datetime.now() - timedelta(days=OWN_WINDOW_DAYS)).strftime('%Y-%m-%d')
    accounts = tool.own_stats(matches, since)
    data = {'generated': datetime.now().isoformat(timespec='seconds'), 'since': since, 'accounts': accounts}
    tmp = OWN_PATH.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=1), encoding='utf8'); tmp.replace(OWN_PATH)
    default_stats().own = accounts
    log.info('world arena own stats refreshed since %s: %s', since,
             {a: v.get('matches') for a, v in accounts.items()})
    return True
