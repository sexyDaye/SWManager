"""One-time split of slot 3 flags when 훈익 replaced 희옥 at 12:35 on 2026-12-09 (design 36).

Run only while the manager is stopped. Since 12:35 the account3 flags mixed 희옥's records (World Arena 30 matches,
world boss, dungeon choice) with 훈익's live game state (karzhan dimension batch, exploration timer, arena drain,
resource snapshots). This copies the slot's flags to 'account3#hunik', resets 희옥-only records there, and removes
the 훈익-era runtime state from 희옥's own flags so that 희옥 re-checks her game when she comes back. Every value
is saved to a JSON backup first.

    python tools/split_identity_flags.py            # dry run
    python tools/split_identity_flags.py --apply
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLOT, KEY = 'account3', 'hunik'
SLOT_FLAGS = {'manual_pause', 'crystal_blocked'}
# 희옥's own records: 훈익 starts without them.
HUNIK_FRESH = {'world_arena_task', 'world_arena_manual_validation', 'user_dungeon_priority', 'arena_tier',
               'arena_match_avoid', 'arena_match_fought', 'world_boss_daily', 'world_boss_task',
               'world_boss_check_at', 'world_boss_available_at', 'challenge_task', 'tower_task',
               'dimension_arena_task', 'ameria_snapshot', 'sale_reopen'}
HUNIK_SET = {'dungeon': 'giant'}
# 훈익's live game state since 12:35: 희옥 re-checks these from her own screen when she returns.
HEEOK_DROP = {'dimension_task', 'activity_transition', 'exploration_task', 'exploration_timer', 'exploration_probe_at',
              'exploration_request', 'red_energy_snapshot', 'wings_snapshot', 'crystal_snapshot',
              'ameria_display_snapshot', 'arena_context', 'arena_next_probe', 'energy_hold', 'energy_notice_return'}


def main(apply):
    db = sqlite3.connect(ROOT / 'data-runtime' / 'ledger.sqlite3')
    rows = dict(db.execute('SELECT name,value FROM account_flags WHERE account=?', (SLOT,)).fetchall())
    target = SLOT + '#' + KEY
    existing = dict(db.execute('SELECT name,value FROM account_flags WHERE account=?', (target,)).fetchall())
    if existing:
        raise SystemExit(f'{target} already has {len(existing)} flags; refusing to overwrite')
    plan_copy = {n: v for n, v in rows.items() if n not in SLOT_FLAGS and n not in HUNIK_FRESH}
    plan_copy.update({n: json.dumps(v) for n, v in HUNIK_SET.items()})
    plan_drop = sorted(n for n in HEEOK_DROP if n in rows)
    print('copy to', target, len(plan_copy), sorted(plan_copy))
    print('fresh for hunik', sorted(n for n in HUNIK_FRESH if n in rows))
    print('drop from', SLOT, plan_drop)
    if not apply:
        print('dry run');return
    backup = ROOT / 'data-runtime' / f'identity-split-{SLOT}-{time.strftime("%Y%m%d-%H%M%S")}.json'
    backup.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    with db:
        db.executemany('INSERT INTO account_flags VALUES (?,?,?)', [(target, n, v) for n, v in plan_copy.items()])
        db.executemany('DELETE FROM account_flags WHERE account=? AND name=?', [(SLOT, n) for n in plan_drop])
    print('backup', backup)


if __name__ == '__main__':
    main('--apply' in sys.argv)
