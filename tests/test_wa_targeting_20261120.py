"""2026-11-20 World Arena audit (11-19/11-20 battles): invincible enemies hit.

1. Match 68c4da61 (account2, Water Valkyrja turn 43): three enemies alive, only
   the invincible one's arrow was read; the other two arrows sat behind the
   combat timer. One arrow looked like a provoke, so S2 was withheld and the
   invincible enemy was hit with S1 while a 44% enemy was free.
2. Match 8c5b0c1d (account2): the invincible icon over the rightmost enemy was
   owned by its left neighbour (no penalty for icons right of a bar), so the
   really invincible enemy looked hittable.
"""
import json
import math
import unittest
from pathlib import Path
from PIL import Image

from swmanager.world_arena_screen import ArrowTargets, normalized
from rta_local.status_effects import DebuffReader, StatusIcons
from rta_local.policy import kill_order
from swmanager.skill_catalog import SkillPlanner, UnitState

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'evidence/wa-targeting-20261120'
ACCOUNTS = ('account1', 'account2', 'account3')


def read(account, name):
    spec = json.loads((ROOT / f'profiles/world-arena-{account}.json').read_text(encoding='utf8'))
    with Image.open(ROOT / spec['arrow_reference']) as reference:
        arrows = ArrowTargets(reference, spec['arrow_boxes'])
    raw = Image.open(EVIDENCE / name).convert('RGB')
    return DebuffReader().read(normalized(raw), arrows.describe(normalized(raw), target_side='enemy'), raw=raw)


def states(units):
    return [UnitState(u['id'], u['hp'], buffs=set(u.get('buffs') or ()), debuffs=set(u.get('debuffs') or ()),
                      affinity=u.get('affinity', 'unknown')) for u in units]


class TimerHiddenArrows(unittest.TestCase):
    def test_all_three_enemies_are_targets_all_accounts(self):
        for account in ACCOUNTS:
            units = read(account, 'timer-hidden-arrows-account2.jpg')
            self.assertEqual(len(units), 3, account)
            self.assertEqual([bool(set(u['buffs']) & {'invincible'}) for u in units], [False, False, True], account)
            self.assertEqual([u['affinity'] for u in units], ['green', 'yellow', 'yellow'], account)

    def test_provoke_without_hidden_arrows_still_has_one_target(self):
        # Same frame with the two timer-covered arrows replaced by the sky next
        # to them and a real Provoke icon on our side: no arrow may be invented
        # and the single arrow stays the only legal target.
        import numpy as np
        spec = json.loads((ROOT / 'profiles/world-arena-account2.json').read_text(encoding='utf8'))
        with Image.open(ROOT / spec['arrow_reference']) as reference:
            arrows = ArrowTargets(reference, spec['arrow_boxes'])
        a = np.asarray(Image.open(EVIDENCE / 'timer-hidden-arrows-account2.jpg').convert('RGB')).copy()
        for x0, x1 in ((860, 955), (1160, 1255)):
            a[0:135, x0:x1] = a[0:135, x1 + 40:x1 + 40 + (x1 - x0)]
        icon = np.asarray(Image.open(ROOT / 'profiles/templates/world_arena/status_provoke.png').convert('RGB'))
        a[520:568, 1480:1528] = icon                       # over the right ally's HP bar
        units = arrows.describe(normalized(Image.fromarray(a)), target_side='enemy')
        self.assertEqual([u['arrow'] for u in units], [[781, 92]])

    def test_one_arrow_without_provoke_makes_every_enemy_a_target_all_accounts(self):
        # Live 10:26 account1 (after the first fix): three arrows only peek above
        # the timer; without a Provoke icon all four enemies are legal.
        for account in ACCOUNTS:
            units = read(account, 'timer-hidden-three-arrows-account1.jpg')
            self.assertEqual(len(units), 4, account)

    def test_real_provoke_icon_is_recognized(self):
        with Image.open(EVIDENCE / 'provoke-icon-account3.jpg') as im:
            self.assertTrue(ArrowTargets.provoke_visible(normalized(im)))
        for name in ('timer-hidden-arrows-account2.jpg', 'invincible-owner-account2.jpg', 'timer-hidden-three-arrows-account1.jpg'):
            with Image.open(EVIDENCE / name) as im:
                self.assertFalse(ArrowTargets.provoke_visible(normalized(im)), name)

    def test_kill_order_hits_the_free_low_enemy_not_the_invincible(self):
        order = kill_order(states(read('account2', 'timer-hidden-arrows-account2.jpg')))
        self.assertEqual(order[0].id, 'enemy:1')
        self.assertEqual(order[-1].id, 'enemy:2')

    def test_water_valkyrja_uses_seal_of_water_on_the_free_enemy(self):
        planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        enemies = states(read('account2', 'timer-hidden-arrows-account2.jpg'))
        d = planner.choose('13811', UnitState('actor', math.nan), [], enemies, {1234: True, 1241: True},
                           target_context={"target_uid": None, "traits": {}})
        self.assertEqual((d.slot, d.target_id), (2, 'enemy:1'))


class IconOwnership(unittest.TestCase):
    def test_rightmost_invincible_icon_belongs_to_its_own_enemy_all_accounts(self):
        for account in ACCOUNTS:
            units = read(account, 'invincible-owner-account2.jpg')
            self.assertEqual(len(units), 4, account)
            self.assertTrue(all('invincible' in u['buffs'] for u in units), account)

    def test_owner_distance_prefers_the_bar_the_strip_starts_at(self):
        own, left = (755, 94, 60, 9), (601, 92, 60, 9)
        icon = (751, 66)
        self.assertLess(StatusIcons.owner_distance(own, *icon), StatusIcons.owner_distance(left, *icon))
        # An icon well inside the left enemy's strip still belongs to it.
        self.assertLess(StatusIcons.owner_distance(left, 676, 66), StatusIcons.owner_distance(own, 676, 66))


if __name__ == '__main__':
    unittest.main()
