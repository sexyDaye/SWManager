"""Tunable weights of the World Arena threat / power model (design 25 §15.2, P2; 2026-11-25).

User: "추후에 몬스터들 데이터들이 넘어올건데 그거랑 가중치 잘 매길수있도록 기초를 잘 다져놔야해요".
Every coefficient lives in data-reference/power-weights.json (version, source, updated) so learned
values (tools/fit_power_weights.py) or hand corrections apply without code changes. Code calls
`w('threat.r0', 0.15)`: the file value wins, the default keeps the engine working without the file.
`write_defaults()` regenerates the file from the code defaults + the status catalog.
"""
from functools import lru_cache
import json
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / 'data-reference/power-weights.json'

DEFAULTS = {
    'threat': {'r0': 0.15, 'r0_fast': 0.35, 'gamma': 1.5, 'main_weight': 1.5, 'neutral_base': 20.0,
               'skill_norm': 4.0, 'disabled_factor': 0.3, 'our_low_hp_bonus': 4.0, 'low_hp_burst_bonus': 10.0,
               'second_form_bonus': 6.0},
    'dealer_danger': {'D1': 40, 'D2': 32, 'D3': 24},
    'duration': {'1': 1.0, '2': 1.3, '3': 1.5},
    'portrait': {'enabled': False, 'min_score': 0.75, 'min_margin': 0.02, 'hue_margin': 0.03},
    'power': {'disabled': 0.3, 'disabled_floor': 0.05, 'tempo_k': 0.4, 'tempo_cap': 0.5,
              'silenced_or_provoked': 0.6, 'theirs_scale': 0.5,
              'strip_relief': 0.5, 'cleanse_relief': 0.5,
              'offense': {'attack_up': 1.25, 'crit_up': 1.1, 'berserk': 1.3, 'attack_break': 0.75, 'glancing': 0.85}},
    # Design 26 (2026-11-25): default kill priority per monster + violent / extra-turn rounds.
    # Enabled 2026-11-25 21:25 after the user reviewed docs/design/kill-priority-review.md ("켜고 실전 반영").
    'kill_priority': {'enabled': True, 'coef': {'T': 25, 'K': 30, 'B': 15, 'U': 20, 'M': 10},
                      'danger_lo': 15.0, 'danger_span': 0.35, 'chain_on_kill': 6.0, 'tempo_skill': 0.2,
                      'reviver_floor': 50.0, 'support_skill_factor': 0.5, 'dealer_bonus': 8.0},
    'violent': {'proc': 0.22, 'chain': True, 'p_cap': 0.6, 'prior_n': 4, 'second': 0.5},
    'extra_turn': {'skill_p': 0.5},
    # §15.3 (2026-11-26): enemy control kits (rta_local/tempo.py) and our lost turns.
    'tempo': {'gauge': 1.0, 'cc': 1.0, 'cd_up': 0.5, 'defense_break': 0.3, 'single_target': 0.25,
              'applied_per_ally': 3.0, 'applied_cap': 9.0, 'cause_min': 0.15},
    # User 2026-11-25: engines are shared, but win/loss learning uses only 옥절 (account2, best runes);
    # 다에·희옥 data improves engine/recognition errors only.
    # Design 33 (2026-12-01): per-match threat/calibration/category corrections are frozen at the 12-01 baseline
    # (qa-native/okjeol-baseline-20261201). 808 matches stayed at 50% while 177 monsters were re-tuned from 2-20
    # matches each; changes now pass an offline gate first. Reviews and reports still run.
    'learning': {'outcome_accounts': ['account2'], 'corrections_frozen': True},
}


def corrections_frozen():
    """Design 33: True while learned threat_adj / calibration / category_mult must not change automatically."""
    return bool(w('learning.corrections_frozen', True))


@lru_cache(maxsize=1)
def table():
    try:
        return json.loads(PATH.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {}


def w(path, default=None):
    """Weight by dotted path: file first, then code DEFAULTS, then `default`."""
    for source in (table(), DEFAULTS):
        node = source
        for part in path.split('.'):
            if not isinstance(node, dict) or part not in node:
                node = None
                break
            node = node[part]
        if node is not None:
            return node
    return default


def outcome_accounts():
    """Accounts whose match results may train or bias decisions (user rule 2026-11-25: 옥절 only)."""
    return tuple(w('learning.outcome_accounts', ['account2']) or ())


def write_defaults(source='code defaults 2026-11-25'):
    from rta_local.status_catalog import STATUS
    data = json.loads(json.dumps(DEFAULTS))
    data['status'] = {k: {f: v[f] for f in ('threat', 'ehp') if f in v} for k, v in STATUS.items()}
    data.update({'version': 1, 'source': source, 'updated': '2026-11-25',
                 'note': 'Edit or replace with tools/fit_power_weights.py output (needs >= 50 matches).'})
    PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    table.cache_clear()
    return PATH
