"""SWC Special Battle draft: counter picks from a fixed 50-monster pool.

2026-11-20 사용자: SWC 몬스터는 정해져 있으니 상대 픽에 상성 유리한 픽으로 승률을
올리고, 픽 순서·승패를 로그로 모아 "어떤 몬스터 상대로 어떤 게 좋은지" 데이터를 뽑는다.

Scoring = existing draft engine (rta_local.policy.DraftPolicy: threat/answer
mechanics, team roles, ban resilience) with account=None (no ranked fixed core)
+ SwcStats:
  - element advantage of x over each opponent pick (fixed SWC builds),
  - our own SWC results: x's win rate and x-vs-y win rate (all accounts,
    shrunk toward 0 for small samples so a few games never dominate),
  - Guardian meta as a weak prior (builds differ from the SWC fixed builds).
Records stay in data-runtime/swc (never challenge/ranked).

2026-11-21 user rule: the same draft engine serves the Challenge too ("SWC와 챌린지는
사용하는 몬스터가 다르니 각각 어제 데이터로 유리한 픽 판단"). One engine, one data set
per mode: mode='challenge' reads data-runtime/challenge only. Records before per-match
drafts were saved are rebuilt from evidence (tools/rebuild_mode_drafts.py ->
<mode>/draft-history.jsonl). Own results are measured against the mode's own average
win rate (challenge 30%, SWC 34%), not 50%, and an opponent monster that beats us
raises its ban threat.
"""
import json
import logging
import time
from pathlib import Path

from rta_local.meta_stats import MetaStats

LOG = logging.getLogger('swmanager')
ROOT = Path(__file__).resolve().parents[1]
SWC_DIR = ROOT / 'data-runtime' / 'swc'

BEATS = {'Water': 'Fire', 'Fire': 'Wind', 'Wind': 'Water'}
ELEMENT_EDGE = .02      # win-rate delta per opponent; x100 x2.5 = 5 draft points
OWN_PAIR_PRIOR = 10     # games before an observed SWC matchup counts half
OWN_BASE_PRIOR = 15
# 2026-11-21: same predictive power for 5..50 (challenge day split); 25 keeps a 2-game SWC
# pair from outweighing the mechanics (2/2 -> ~13 points instead of ~27).
OWN_SYNERGY_PRIOR = 25
META_SCALE = .5         # Guardian builds differ from the SWC fixed builds


def element_edge(x_element, y_element):
    """+1 when x hits y with advantage, -1 when y hits x, light/dark mutual = 0."""
    if BEATS.get(x_element) == y_element:
        return 1
    if BEATS.get(y_element) == x_element:
        return -1
    return 0


def load_matches(folder=None, mode='swc'):
    """Finished matches of a mode. User 2026-11-25: rune quality differs per account, so for modes played
    with our own monsters (challenge) only 옥절's (account2) results train the draft; SWC special battles use
    fixed-build loaned monsters, so every account's results stay."""
    folder = Path(folder or ROOT / 'data-runtime' / mode)
    rows = _load_all_matches(folder, mode)
    if mode == 'swc':
        return rows
    from rta_local.weights import outcome_accounts
    keep = set(outcome_accounts())
    return [r for r in rows if r.get('account') in keep]


def _load_all_matches(folder, mode):
    rows = {}
    for path in sorted(folder.glob('managed-account*.json')):
        try:
            data = json.loads(path.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        if data.get('mode') != mode:
            continue
        for match in data.get('matches', []):
            if match.get('result') in ('victory', 'defeat', 'draw'):
                rows[match.get('id')] = {**match, 'account': data.get('account')}
    try:
        history = (folder / 'draft-history.jsonl').read_text(encoding='utf8').splitlines()
    except OSError:
        history = []
    for line in history:
        try:
            old = json.loads(line)
        except ValueError:
            continue
        row = rows.get(old.get('id'))
        if row is None or (old.get('draft') or {}).get('remaining') and not (row.get('draft') or {}).get('remaining'):
            rows[old.get('id')] = {**(row or {}), **old}
        else:
            # 2026-11-21: records saved before the hidden-ban fix lack our_ban (the
            # banned monster then counted as fielded); fill only what is missing.
            draft = dict(row.get('draft') or {})
            fill = {k: v for k, v in (old.get('draft') or {}).items() if v and not draft.get(k)}
            if fill:
                rows[old.get('id')] = {**row, 'draft': {**draft, **fill}}
    return list(rows.values())


def fielded(draft):
    """Our 4 that fought (5 picks minus the opponent's ban) and their 4."""
    own = draft.get('remaining') or [m for m in draft.get('own', []) if m != draft.get('their_ban')]
    opp = [m for m in draft.get('opponent', []) if m and m != draft.get('our_ban')]
    return own, opp


OPP_PRIOR = 15         # games before 'our win rate when they field y' counts half
MEAN_PRIOR = 20        # virtual 50% games in the mode average


class SwcStats(MetaStats):
    def __init__(self, monsters, matches=None, mode='swc'):
        super().__init__()
        self.mode = mode
        self.elements = {str(k): v.get('element') for k, v in monsters.items()}
        self.refresh(matches)

    def refresh(self, matches=None):
        matches = load_matches(mode=self.mode) if matches is None else matches
        self.pair = {}
        self.single = {}
        self.against_us = {}
        self.together = {}
        drafted = 0
        wins = 0
        for m in matches:
            won = m['result'] == 'victory'
            own, opp = fielded(m.get('draft') or {})
            own = [str(x) for x in dict.fromkeys(own)]
            if own:
                drafted += 1; wins += won
            for i, x in enumerate(own):
                s = self.single.setdefault(x, [0, 0]); s[0] += 1; s[1] += won
                for y in opp:
                    p = self.pair.setdefault(x, {}).setdefault(y, [0, 0]); p[0] += 1; p[1] += won
                for z in own[i + 1:]:
                    t = self.together.setdefault(tuple(sorted((x, z))), [0, 0]); t[0] += 1; t[1] += won
            for y in opp:
                s = self.against_us.setdefault(y, [0, 0]); s[0] += 1; s[1] += won
        self.match_count = len(matches)
        # The mode's own average: every SWC/challenge monster sits below 50% while
        # our win rate is ~30-34%, so 50% would penalise everything alike.
        # (20 virtual 50% games keep a tiny or one-sided history from defining the average.)
        self.mean = (wins + .5 * MEAN_PRIOR) / (drafted + MEAN_PRIOR)

    def relative(self, rec, prior):
        return (rec[1] / rec[0] - self.mean) * rec[0] / (rec[0] + prior) if rec and rec[0] else 0.0

    def element(self, x, y):
        return ELEMENT_EDGE * element_edge(self.elements.get(str(x)), self.elements.get(str(y)))

    def observed_vs(self, x, y):
        return self.relative(self.pair.get(str(x), {}).get(str(y)), OWN_PAIR_PRIOR)

    def vs(self, x, y):
        return META_SCALE * super().vs(x, y) + self.observed_vs(x, y) + self.element(x, y)

    def base(self, x):
        return META_SCALE * super().base(x) + self.relative(self.single.get(str(x)), OWN_BASE_PRIOR)

    def own_synergy(self, x, y):
        """2026-11-21 10:15: our own result when x and y fought together, beyond the two
        monsters' own win rates (base already counts those), shrunk for small samples.
        Challenge: past days -> next day r +0.12 (37/99 -> 47/99 by tercile)."""
        rec = self.together.get(tuple(sorted((str(x), str(y)))))
        sx, sy = self.single.get(str(x)), self.single.get(str(y))
        if not rec or not sx or not sy:
            return 0.0
        expected = (sx[1] / sx[0] + sy[1] / sy[0]) / 2
        return (rec[1] / rec[0] - expected) * rec[0] / (rec[0] + OWN_SYNERGY_PRIOR)

    def synergy(self, x, y):
        return META_SCALE * super().synergy(x, y) + self.own_synergy(x, y)

    def threat(self, enemy, own=()):
        # + how much lower our win rate is when the opponent fields `enemy`.
        return super().threat(enemy, own) - self.relative(self.against_us.get(str(enemy)), OPP_PRIOR)

    def own_delta(self, account, x, kind='monsters'):
        return 0.0   # ranked per-account history does not apply to SWC builds

    def own_vs_delta(self, account, x, e):
        return 0.0   # 2026-12-07: same for the ranked pair record


class SwcDraft:
    """Pick/ban decisions for SWC on top of the shared draft engine."""

    def __init__(self, planner, matches=None, mode='swc'):
        from rta_local.policy import DraftPolicy
        self.mode = mode
        self.stats = SwcStats(planner.monsters, matches, mode)
        self.policy = DraftPolicy(planner, stats=self.stats)
        self.policy.FIXED_CORE = {}
        self.policy.PRESSURE = {}
        self.last = None

    def refresh(self):
        self.stats.refresh()
        self.policy._rank_picks.cache_clear()

    def pick(self, available, own, opponents, picks_left=1):
        if not available:
            return None, []
        ranked = list(self.policy.pick_order(tuple(available), tuple(own), None,
                                             tuple(str(o) for o in opponents), picks_left=max(1, picks_left)))
        ranked += [m for m in available if m not in ranked]
        top = ranked[:3]
        self.last = {'picked': ranked[0], 'top': top, 'opponents': list(opponents), 'own': list(own),
                     'element_edge': {m: sum(element_edge(self.stats.elements.get(m), self.stats.elements.get(str(o)))
                                             for o in opponents) for m in top}}
        LOG.info('%s draft pick=%s top=%s opponents=%s own=%s edge=%s', self.mode, ranked[0], top, list(opponents),
                 list(own), self.last['element_edge'])
        return ranked[0], top

    def ban(self, opponent_slots, identities, own):
        slot = self.policy.ban(list(opponent_slots), dict(identities or {}), own=tuple(own), account=None)
        LOG.info('%s draft ban=%s (%s) own=%s', self.mode, slot, (identities or {}).get(slot), list(own))
        return slot


def append_pick_log(state_path, match, account):
    """One JSON line per finished match, in pick order, next to the records file."""
    path = Path(state_path).parent / 'pick-log.jsonl'
    row = {'account': account, 'id': match.get('id'), 'day': match.get('day'), 'ended': match.get('ended'),
           'result': match.get('result'), **(match.get('draft') or {})}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf8') as out:
        out.write(json.dumps(row, ensure_ascii=False) + '\n')


def export_report(folder=None, names=None):
    """CSV reports (Excel opens them): matchups, monsters, first-pick."""
    import csv
    folder = Path(folder or SWC_DIR)
    matches = load_matches(folder)
    names = names or {}
    label = lambda m: names.get(m, m)
    pair, own_stat, opp_stat, first = {}, {}, {}, {'own': [0, 0], 'opp': [0, 0]}
    for m in matches:
        won = m['result'] == 'victory'
        d = m.get('draft') or {}
        own, opp = fielded(d)
        for x in own:
            s = own_stat.setdefault(x, [0, 0]); s[0] += 1; s[1] += won
            for y in opp:
                p = pair.setdefault((x, y), [0, 0]); p[0] += 1; p[1] += won
        for y in opp:
            s = opp_stat.setdefault(y, [0, 0]); s[0] += 1; s[1] += won
        side = (d.get('sequence') or [{}])[0].get('side')
        if side in first:
            first[side][0] += 1; first[side][1] += won
    out = folder / 'report'
    out.mkdir(parents=True, exist_ok=True)
    rate = lambda g, w: round(100 * w / g, 1) if g else ''
    with (out / 'matchups.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['우리 몬스터', '상대 몬스터', '판수', '승', '승률%'])
        for (x, y), (g, wins) in sorted(pair.items(), key=lambda kv: (-kv[1][0], kv[0])):
            w.writerow([label(x), label(y), g, wins, rate(g, wins)])
    with (out / 'monsters.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['몬스터', '우리 출전', '우리 출전 승률%', '상대 출전', '상대 출전 시 우리 승률%'])
        for m in sorted(set(own_stat) | set(opp_stat), key=lambda m: -(own_stat.get(m, [0])[0] + opp_stat.get(m, [0])[0])):
            g, wins = own_stat.get(m, [0, 0]); og, owins = opp_stat.get(m, [0, 0])
            w.writerow([label(m), g, rate(g, wins), og, rate(og, owins)])
    with (out / 'first-pick.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['선픽', '판수', '승', '승률%'])
        for side, (g, wins) in first.items():
            w.writerow(['우리 선픽' if side == 'own' else '상대 선픽', g, wins, rate(g, wins)])
    return out, len(matches)


class PoolLearner:
    """2026-11-20 17:12: the SWC draft pool shows 50 tiles over several pages and
    only 27 had draft-style portraits, so most tiles stayed unknown and the game
    auto-picked. An unknown pool tile is matched against the catalog icons
    (face + colour, the opponent matcher); a pool monster found that way becomes
    a live portrait at once and is saved for the next runs."""
    MAX_NEW_PER_FRAME = 4

    def __init__(self, reader, folder):
        self.reader = reader
        self.folder = Path(folder)
        self.pool = set(map(str, reader.favorites))
        self.tried = set()

    def install(self):
        original = self.reader.pool
        grid = self.reader.pool_grid

        def pool_grid(im):
            cells = grid(im)
            if not getattr(self.reader, '_swc_realign', False):
                return cells          # 20:35 speed: no extra identity pass on ordinary frames
            self.reader._swc_realign = False
            known = sum(self.reader.identity(im[y:y + 73, x:x + 73])[0] is not None for x, y in cells[:11])
            if known >= 4:
                return cells
            # A drag at the right edge stops at an arbitrary offset: search the column phase.
            best, best_known = None, known
            for start in range(0, 84, 6):
                first = start if start >= 70 else start + 84
                row = [(first + 84 * c, 387) for c in range(11) if first + 84 * c + 73 <= 1000]
                found = sum(self.reader.identity(im[y:y + 73, x:x + 73])[0] is not None for x, y in row)
                if found > best_known:
                    best, best_known = first, found
            if best is None:
                return cells
            self.reader.pool_origin = best
            return [(best + 84 * c, 387 + 82 * r) for r in range(2) for c in range(11) if best + 84 * c + 73 <= 1000]
        self.reader.pool_grid = pool_grid

        def pool(im, tentative, opponent):
            try:
                self.learn(im)
            except Exception:
                LOG.exception('swc pool learning failed')
            available, controls = original(im, tentative, opponent)
            # 2026-11-20 17:37 account1: a PRE-BAN monster (dimmed tile, red no-entry
            # mark) was picked; the game answered '밴 몬스터는 사용할 수 없습니다'.
            banned = [m for m in available if m in controls and self.banned_tile(im, *controls[m])]
            seen = getattr(self.reader, 'swc_banned', None)
            if seen is None:
                seen = self.reader.swc_banned = set()
            if getattr(self.reader, 'roster_match', None) != getattr(self, 'banned_match', None):
                seen.clear(); self.banned_match = getattr(self.reader, 'roster_match', None)
            seen.update(banned)
            if banned:
                if banned != getattr(self, 'last_banned', None):
                    LOG.info('swc pool banned %s', banned)
                self.last_banned = banned
                available = [m for m in available if m not in banned]
                controls = {m: v for m, v in controls.items() if m not in banned}
            return available, controls
        self.reader.pool = pool
        return self

    BAN_MARK = .15   # red-dominant share of the tile's lower-right corner (banned .22-.27, others <= .065)

    @staticmethod
    def banned_tile(im, cx, cy):
        import numpy as np
        c = np.asarray(im)[cy + 8:cy + 34, cx + 6:cx + 34].astype(float)
        if c.size == 0:
            return False
        r, g, b = c[..., 0], c[..., 1], c[..., 2]
        return float(((r > 60) & (r > 2.2 * g) & (r > 2.2 * b)).mean()) > PoolLearner.BAN_MARK

    def learn(self, im):
        import cv2
        import numpy as np
        from PIL import Image
        from rta_local.portrait import DenseCatalogPortraits
        if not hasattr(self, 'dense'):
            self.dense = DenseCatalogPortraits((self.reader.root / self.reader.profile['catalog']).parent)
        new = 0
        for x, y in self.reader.pool_grid(im):
            tile = np.ascontiguousarray(im[y:y + 73, x:x + 73])
            if tile.shape[:2] != (73, 73):
                continue
            key = tile[18:58:4, 18:62:4].tobytes()
            if key in self.tried:
                continue
            self.tried.add(key)       # each distinct tile is examined once
            if self.reader.identity(tile)[0] is not None:
                continue
            mid = self.dense.identify(tile)
            if mid not in self.pool or mid in self.reader.portraits:
                continue
            picture = Image.fromarray(tile).resize((74, 74), Image.Resampling.LANCZOS)
            self.folder.mkdir(parents=True, exist_ok=True)
            picture.save(self.folder / f'{mid}.png')
            self.reader.portraits[mid] = cv2.GaussianBlur(
                np.asarray(picture.convert('RGB').resize((100, 100)), np.float32), (3, 3), 0)
            LOG.info('swc pool portrait learned %s', mid)
            new += 1
            if new >= self.MAX_NEW_PER_FRAME:
                break
