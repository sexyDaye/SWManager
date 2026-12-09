"""Skill choice learned from 심판자3 replays (design 34 B2, 2026-12-02).

data-reference/replay-policy.json (tools/claude/replay_bench.py --save): for each monster and each set of ready skill
slots, how often top players used each slot. Held-out replays: this choice matched the players 57% of turns, the
engine's SkillPlanner 47%. Used by rta_local.policy.LocalController to steer the skill when the learned slot is ready;
the engine's own checks (targets, bombs, protection) still decide whether that skill can be used.
"""
import json
import os
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / 'data-reference' / 'replay-policy.json'
STATE_MIN = 3        # turns seen for (monster, ready set)
ACTOR_MIN = 5        # turns seen for the monster at all (fallback)
_cache = {'mtime': None, 'skill': {}}


def _skill():
    try:
        m = os.path.getmtime(PATH)
    except OSError:
        return {}
    if _cache['mtime'] != m:
        try:
            _cache['skill'] = json.loads(PATH.read_text(encoding='utf-8')).get('skill') or {}
        except (OSError, ValueError):
            _cache['skill'] = {}
        _cache['mtime'] = m
    return _cache['skill']


def skill_slot(actor, ready_slots):
    """Most used slot among `ready_slots` (strings '1'..'4') for this monster, or None without data."""
    ready = sorted(str(s) for s in ready_slots)
    if not ready:
        return None
    pol = _skill()
    state = (pol.get('by_state') or {}).get('%s|%s' % (actor, ','.join(ready)))
    if state and sum(state.values()) >= STATE_MIN:
        best = max(state, key=state.get)
        if best in ready:
            return best
    actor_counts = (pol.get('by_actor') or {}).get(str(actor))
    if actor_counts and sum(actor_counts.values()) >= ACTOR_MIN:
        cand = [s for s in ready if s in actor_counts]
        if cand:
            return max(cand, key=lambda s: actor_counts[s])
    return None
