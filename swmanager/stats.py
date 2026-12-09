"""'통계' — one structured summary per account for the manager and KakaoTalk.

User 2026-11-13: the statistics text was unreadable. Both screens now show the
same short, aligned rows (label : value), today first; details stay in tabs /
extra buttons.
"""
from datetime import datetime

NAMES = {'account1': '1번 계정', 'account2': '2번 계정', 'account3': '3번 계정'}


def record(w, l, d=0):
    n = w + l + d
    if not n:
        return '기록 없음'
    return f'{w}승 {l}패' + (f' {d}무' if d else '') + f'  ({round(100 * w / n)}%)'


def today_rows(manager):
    """[(account, [(label, value), ...])] for today, plus totals."""
    from .battle_log import shared, today
    honor = manager.honor.report()
    log = shared(manager.cfg['data_dir'])
    battles = log.report().get(today(), {})
    arena_medals = log.arena_medal_gains()
    out = []
    workers = {w.id: w for w in manager.workers}
    for account in sorted(set(honor['accounts']) | set(battles) | {w.id for w in manager.workers}):
        h = honor['summary'].get(account, {})
        b = battles.get(account, {})
        wa_w, wa_n = h.get('today_wins', 0), h.get('today_matches', 0)
        # 2026-11-13 user: one line per content — its record and its medals
        # together, never 월드아레나/아레나 alternating on separate lines.
        wa_medal = f"훈장 +{h.get('today', 0):,}" + (f" (보유 {h['balance']:,})" if isinstance(h.get('balance'), int) else '')
        from .honor import reward_note
        note=reward_note(h.get('today_loss_gain',0),h.get('today_pending',0))
        if note:wa_medal+=' · '+note
        ar_balance = arena_medals.get(account, {}).get('balance')
        ar_medal = f"훈장 +{b.get('arena_medals', 0):,}" + (f" (보유 {ar_balance:,})" if isinstance(ar_balance, int) else '')
        rows = [
            ('월드아레나', record(wa_w, wa_n - wa_w) + (f" · 부전승 {h['today_forfeits']}" if h.get('today_forfeits') else '') + '  |  ' + wa_medal),
            ('아레나', record(b.get('arena:victory', 0), b.get('arena:defeat', 0), b.get('arena:draw', 0)) + '  |  ' + ar_medal),
            ('차원 아레나', record(b.get('dimension_arena:victory', 0), b.get('dimension_arena:defeat', 0))),
            ('번개', f"{b.get('energy_used', 0):,} 사용" + (f" (구매 {b['energy_bought']:,})" if b.get('energy_bought') else '')
                     + f"  |  붉은 번개 {b.get('red_used', 0):,} 사용"),
        ]
        worker = workers.get(account)
        if worker is not None and hasattr(worker, 'status'):
            # 2026-11-13 user: Ameria blessing remaining, with its reading age.
            from .reports import ameria_balance_text
            text = ameria_balance_text(worker.status())
            rows.append(('아메리아', text.replace('아메리아 축복 ', '').replace('미확인', '확인 전')))
        out.append((account, rows))
    total = sum(honor['summary'].get(a, {}).get('today', 0) for a in honor['accounts'])
    return out, total, honor['generated']


def kakao_text(manager):
    rows, total, now = today_rows(manager)
    lines = [f'📊 오늘 통계  ({now:%m.%d %H:%M})']
    for account, items in rows:
        lines += ['', f'■ {NAMES.get(account, account)}']
        lines += [f'  [{label}] {value}' for label, value in items]
    lines += ['', f'3계정 월드아레나 훈장 합계 : +{total:,}']
    return '\n'.join(lines)


def kakao_days(manager, days=5):
    """Last N days, one compact block per day."""
    from .battle_log import shared
    log = shared(manager.cfg['data_dir']).report()
    honor = manager.honor.report()
    medals = {k: v for k, v in honor['daily']}
    keys = sorted({k for k in log if len(k) == 10} | set(medals), reverse=True)[:days]
    lines = [f'📊 최근 {days}일 통계']
    for day in keys:
        lines += ['', f'■ {day[5:].replace("-", ".")}']
        for account in sorted(set(log.get(day, {})) | set(medals.get(day, {}))):
            b = log.get(day, {}).get(account, {}); m = medals.get(day, {}).get(account, {})
            short = NAMES.get(account, account).replace(' 계정', '')
            parts = []
            if m.get('matches'):
                parts.append(f"월드아레나 {m['wins']}승{m['matches'] - m['wins']}패 훈장+{m.get('gain', 0):,}")
                from .honor import reward_note
                note=reward_note(m.get('loss_gain',0),m.get('pending',0))
                if note:parts.append(note)
            for kind, label in (('arena', '아레나'), ('dimension_arena', '차원')):
                w, l = b.get(f'{kind}:victory', 0), b.get(f'{kind}:defeat', 0)
                if w + l or (kind == 'arena' and b.get('arena_medals')):
                    parts.append(f'{label} {w}승{l}패' + (f" 훈장+{b['arena_medals']:,}" if kind == 'arena' and b.get('arena_medals') else ''))
            if b.get('energy_used'):
                parts.append(f"번개 {b['energy_used']:,}")
            if b.get('red_used'):
                parts.append(f"붉은 {b['red_used']:,}")
            if parts:
                lines.append(f'  {short} : ' + ' · '.join(parts))
    return '\n'.join(lines)
