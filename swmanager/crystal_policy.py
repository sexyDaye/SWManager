"""User rule 2026-11-18: crystals are never spent automatically.

Every automatic purchase path (dungeon III/300/90, channel continuous-battle
charge, Kakao '번개충전', Ameria blessing refill, Trial II/200/60, exploration
IV/500/150, World Boss I/100/30) asks this module first. With the default
config nothing is bought: the account waits for natural energy instead
(existing energy hold: below 50 wait, 50 or more resume; Arena keeps draining).

Re-enabling needs an explicit ``"crystal_spending_enabled": true`` in
manager-config.json; no remote command or profile flag can turn it on.

Single exception (user 2026-11-28, "전체 8시간 탐색전투 시작 … 크리스탈 제한없이 1회에 한해"):
an explicit owner request '탐색 8시간 시작' (manager button or authenticated Kakao owner)
creates a grant for THAT request's exploration only: one IV purchase (500 energy / 150
crystals) per account. It is used up when the purchase input is sent and removed when the
request ends or expires. Only exploration.py asks ``granted``; every other path keeps
``allowed(cfg)`` and stays blocked.

Same grant, second source (user 2026-12-04 "게임키잖아? 그럼 우편함 정리하고 탐색전투 선택판매하고
탐색전투 번충 500개짜리 해서 돌려놓고"): every game login by the startup helper (morning_routine
exploration step, source='game_start') = one such exploration request per account. Same limits: IV only,
only when the 8-hour cost (450) is not covered, once, removed when that request ends or after 6 hours.

Exploration is always restarted (user 2026-12-04 14:0x "응 낮에 탐색 끝나도 번충해서 해야해 / 탐색은
무조건이라고 생각하면 돼"): every exploration restart may buy IV (500 energy / 150 crystals) when the
8-hour cost is not covered, at any time of day, without a request. Safety limit: EXPLORATION_DAILY_MAX
purchases per account per Korean day (an 8-hour exploration runs at most 3 times a day). Turned off only by
``"exploration_crystal_restart": false`` in manager-config.json. Every other path stays blocked.

Trial Tower II (user 2026-12-15 23:2x "시탑에서 번개 부족하면 무한루프에 빠지던데 시탑한정으로 60개 크리스탈로
계속번충하도록 해요 노말, 하드대상"): while a Trial Tower run (normal/hard) is short of energy, the II product
(200 energy / 60 crystals) may be bought, again and again, with no request. Safety limit TOWER_DAILY_MAX per
account per Korean day (``"tower_crystal_daily_max"`` changes it). Turned off only by
``"tower_crystal_recharge": false`` in manager-config.json. Only the Tower shortage asks this.
"""
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

DISABLED_TEXT = '크리스탈 사용 안 함 · 번개 자연 회복 대기 (50 이상이면 던전 자동 재개 · 아레나 날개는 계속 소모)'
GRANT_FLAG = 'crystal_grant'
GRANT_SCOPES = {'exploration'}
EXPLORATION_DAILY_FLAG = 'exploration_crystal_daily'
EXPLORATION_DAILY_MAX = 3
EXPLORATION_PRICE = 150
TOWER_DAILY_FLAG = 'tower_crystal_daily'
TOWER_DAILY_MAX = 20
TOWER_PRICE = 60
KST = ZoneInfo('Asia/Seoul')


def allowed(cfg):
    return (cfg or {}).get('crystal_spending_enabled') is True


def heart_purchase_ok(cfg):
    """User 2026-12-10 23:1x ("희옥계정봐봐 자꾸 저렇게 한번씩 쓸데없이 충전한다니까? 탐색전투아니면 구매하지말라고"):
    no energy purchase outside exploration, the hourly mailbox heart purchase (♥500 -> +20) included. Only an
    explicit top-level ``"heart_purchase_enabled": true`` in manager-config.json turns it back on; the old
    ``mailbox.heart_purchase`` option alone no longer does."""
    return (cfg or {}).get('heart_purchase_enabled') is True


def kst_day(wall=None):
    return datetime.fromtimestamp(time.time() if wall is None else wall, KST).date().isoformat()


def exploration_today(store, account):
    d = store.flag(account, EXPLORATION_DAILY_FLAG) or {}
    return d if isinstance(d, dict) and d.get('day') == kst_day() else {'day': kst_day(), 'count': 0}


def exploration_restart_ok(cfg, store, account):
    """Standing exploration permission (user 12-04 14:0x): on unless the config turns it off, under the daily limit."""
    if (cfg or {}).get('exploration_crystal_restart', True) is False:
        return False
    return int(exploration_today(store, account).get('count') or 0) < EXPLORATION_DAILY_MAX


def tower_today(store, account):
    d = store.flag(account, TOWER_DAILY_FLAG) or {}
    return d if isinstance(d, dict) and d.get('day') == kst_day() else {'day': kst_day(), 'count': 0}


def tower_daily_max(cfg):
    try:
        return max(0, int((cfg or {}).get('tower_crystal_daily_max', TOWER_DAILY_MAX)))
    except (TypeError, ValueError):
        return TOWER_DAILY_MAX


def tower_recharge_ok(cfg, store, account):
    """Standing Trial Tower II permission (user 12-15): on unless the config turns it off, under the daily limit."""
    if (cfg or {}).get('tower_crystal_recharge', True) is False:
        return False
    return int(tower_today(store, account).get('count') or 0) < tower_daily_max(cfg)


def note_tower_purchase(store, account):
    """The Tower II confirm input was sent: count it for today."""
    d = tower_today(store, account)
    d.update(count=int(d.get('count') or 0) + 1, last_at=time.time())
    d.pop('drop_explained', None)
    store.flag(account, TOWER_DAILY_FLAG, d)
    return d


def explain_tower_drop(store, account, drop):
    """A drop of exactly 60 within 3 minutes of a Tower II confirm is that purchase (once)."""
    d = store.flag(account, TOWER_DAILY_FLAG) or {}
    if (isinstance(d, dict) and drop == TOWER_PRICE and d.get('last_at')
            and time.time() - float(d['last_at']) <= 180 and not d.get('drop_explained')):
        d['drop_explained'] = time.time()
        store.flag(account, TOWER_DAILY_FLAG, d)
        return True
    return False


def note_exploration_purchase(store, account, request_id=None):
    """The IV confirm input was sent: count it for today (and use up a request grant, if this task has one)."""
    d = exploration_today(store, account)
    d.update(count=int(d.get('count') or 0) + 1, last_at=time.time(), last_request=str(request_id or ''))
    d.pop('drop_explained', None)
    store.flag(account, EXPLORATION_DAILY_FLAG, d)
    if request_id:
        consume(store, account, request_id)
    return d


def explain_exploration_drop(store, account, drop):
    """A drop of exactly the IV price within 3 minutes of an exploration IV confirm is that purchase (once)."""
    d = store.flag(account, EXPLORATION_DAILY_FLAG) or {}
    if (isinstance(d, dict) and drop == EXPLORATION_PRICE and d.get('last_at')
            and time.time() - float(d['last_at']) <= 180 and not d.get('drop_explained')):
        d['drop_explained'] = time.time()
        store.flag(account, EXPLORATION_DAILY_FLAG, d)
        return True
    return False


def grant(store, account, request_id, scope, *, source, ttl):
    if scope not in GRANT_SCOPES:
        raise ValueError('crystal grant scope not allowed: ' + str(scope))
    g = {'id': uuid.uuid4().hex, 'request_id': str(request_id), 'scope': scope, 'remaining': 1,
         'source': str(source), 'created': time.time(), 'expires': time.time() + float(ttl)}
    store.flag(account, GRANT_FLAG, g)
    return g


def current(store, account):
    g = store.flag(account, GRANT_FLAG) or {}
    return g if isinstance(g, dict) and g.get('id') else None


def granted(store, account, scope, request_id):
    """True only for a live, unused grant of this scope bound to this request."""
    g = current(store, account)
    return bool(g and request_id and g.get('scope') == scope and g.get('request_id') == str(request_id)
                and int(g.get('remaining') or 0) > 0 and time.time() < float(g.get('expires') or 0))


def consume(store, account, request_id):
    g = current(store, account)
    if g and g.get('request_id') == str(request_id):
        g.update(remaining=0, used_at=time.time())
        store.flag(account, GRANT_FLAG, g)


def revoke(store, account, request_id=None):
    g = current(store, account)
    if g and (request_id is None or g.get('request_id') == str(request_id)):
        store.flag(account, GRANT_FLAG, {})
