"""Infer battle enemy identities from element affinity (2026-11-25).

Each own turn the enemy HP bars carry an affinity colour relative to the acting monster:
green = we have the element advantage, red = disadvantage, yellow = neutral. Accumulating
these per enemy (uid) narrows its element; a unique element among the drafted opponents still
in the battle (picks minus our ban) names the monster."""
BEATS = {'Fire': {'Wind'}, 'Wind': {'Water'}, 'Water': {'Fire'}, 'Light': {'Dark'}, 'Dark': {'Light'}}
ELEMENTS = ('Fire', 'Water', 'Wind', 'Light', 'Dark')


def allowed(actor_element, affinity):
    """Enemy elements consistent with one observation (None = no information)."""
    if actor_element not in BEATS or affinity not in ('green', 'red', 'yellow'):
        return None
    good = BEATS[actor_element]
    bad = {e for e, b in BEATS.items() if actor_element in b and e not in good}
    if affinity == 'green':
        return set(good)
    if affinity == 'red':
        return bad
    return set(ELEMENTS) - good - bad


class EnemyIdentities:
    def __init__(self, element_of):
        self.element_of = element_of      # com2us id -> element
        self.reset(None, ())

    def reset(self, match, opponents):
        self.match = match
        self.opponents = [str(o) for o in opponents]
        self.possible = {}

    def observe(self, actor_id, enemies):
        actor = self.element_of(str(actor_id)) if actor_id else None
        for e in enemies or ():
            uid = e.get('uid') or e.get('id')
            ok = allowed(actor, e.get('affinity'))
            if ok is None:
                continue
            cur = self.possible.get(uid, set(ELEMENTS))
            nxt = cur & ok
            self.possible[uid] = nxt if nxt else cur     # a contradiction keeps the older evidence

    def identity(self, uid):
        """The drafted opponent this enemy must be, or None while ambiguous."""
        return self.assign().get(uid)

    def assign(self):
        """uid -> opponent, by element constraints plus elimination of already named enemies."""
        out = {}
        changed = True
        while changed:
            changed = False
            taken = set(out.values())
            for uid, elems in self.possible.items():
                if uid in out:
                    continue
                cands = [o for o in self.opponents if o not in taken and self.element_of(o) in elems]
                if len(cands) == 1:
                    out[uid] = cands[0]
                    changed = True
                    break
        return out
