"""Per-enemy skill state and live threat (design 24, stage 5; 2026-11-25).

The engine knows every skill of every drafted monster (data-reference/skill-kb.json): cooldown at
full skill-ups, multiplier, AOE, roles and a per-skill danger. During a battle each identified
enemy keeps `ready[slot] = turns left` — a skill seen in use (stage 3 observation) goes on its
full cooldown, every turn that enemy takes counts it down. Unobserved skills are assumed ready
(worst case). Threat = static danger + danger of the skills that are ready now.
"""
from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def kb():
    path = Path(__file__).resolve().parents[1] / 'data-reference/skill-kb.json'
    try:
        return json.loads(path.read_text(encoding='utf8')).get('monsters', {})
    except (OSError, ValueError):
        return {}


def skills_of(cid):
    return [s for s in (kb().get(str(cid)) or {}).get('skills', []) if not s.get('passive')]


class EnemySkills:
    """Cooldowns of one battle's enemies, keyed by tracked uid."""

    def __init__(self):
        self.match = None
        self.state = {}          # uid -> {'cid': id, 'cd': {slot: turns left}}

    def reset(self, match):
        if match != self.match:
            self.match, self.state = match, {}

    def bind(self, uid, cid):
        row = self.state.get(uid)
        if row is None or row['cid'] != str(cid):
            self.state[uid] = {'cid': str(cid), 'cd': {s['slot']: 0 for s in skills_of(cid)}, 'observed': False}

    def used(self, uid, slot):
        """Stage 3: the enemy was seen using skill `slot` — it goes on its full cooldown."""
        row = self.state.get(uid)
        if not row:
            return
        cd = next((s.get('cooldown') for s in skills_of(row['cid']) if s['slot'] == slot), None)
        row['cd'][slot] = cd or 0
        row['observed'] = True

    def loaded(self, uid):
        """An observed enemy whose big skills are ready again (no static double counting)."""
        row = self.state.get(uid)
        return bool(row and row.get('observed') and threat_bonus(self.ready_danger(uid)))

    def enemy_turn(self, uid):
        row = self.state.get(uid)
        if row:
            row['cd'] = {k: max(0, v - 1) for k, v in row['cd'].items()}

    def ready(self, uid):
        row = self.state.get(uid)
        if not row:
            return []
        return [s for s in skills_of(row['cid']) if row['cd'].get(s['slot'], 0) == 0]

    def ready_danger(self, uid):
        """Danger of the skills ready now (sum; skill 1 counts once, it is always ready)."""
        return sum(s.get('danger', 0.0) for s in self.ready(uid))


def threat_bonus(ready_danger):
    """Priority classes added by ready skills: a loaded big skill (>= 25) moves an enemy up one class."""
    return 1 if ready_danger >= 45 else 0
