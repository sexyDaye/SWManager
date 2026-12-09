"""User targeting policy: skip invincible, (2026-11-20) HP <= 30% first, then defense break, then lowest HP."""
import unittest
from pathlib import Path
import numpy as np
from PIL import Image
from swmanager.skill_catalog import UnitState
from rta_local.policy import kill_order, focus_target_order
from rta_local.status_effects import StatusIcons

ROOT = Path(__file__).resolve().parents[1]


def enemy(i, hp, buffs=(), debuffs=(), uid=None):
    return UnitState(id=f'enemy:{i}', hp=hp, buffs=set(buffs), debuffs=list(debuffs), uid=uid or f'u{i}')


class KillOrderTests(unittest.TestCase):
    def ids(self, units):
        return [u.id for u in units]

    def test_lowest_hp_first_when_nothing_special(self):
        order = kill_order([enemy(0, .9), enemy(1, .15), enemy(2, .5)])
        self.assertEqual(self.ids(order), ['enemy:1', 'enemy:2', 'enemy:0'])

    def test_invincible_is_skipped_even_when_nearly_dead(self):
        order = kill_order([enemy(0, .05, buffs={'invincible'}), enemy(1, .8), enemy(2, .6)])
        self.assertEqual(order[0].id, 'enemy:2')
        self.assertEqual(order[-1].id, 'enemy:0')

    def test_defense_break_first_then_lowest_hp_among_them(self):
        order = kill_order([enemy(0, .4), enemy(1, .9, debuffs={'defense_break'}),
                            enemy(2, .7, debuffs={'defense_break', 'visible_debuff:0'})])
        self.assertEqual(self.ids(order), ['enemy:2', 'enemy:1', 'enemy:0'])

    def test_low_hp_enemy_beats_defense_break_user_20261120(self):
        order = kill_order([enemy(0, .2), enemy(1, .9, debuffs={'defense_break'}),
                            enemy(2, .7, debuffs={'defense_break', 'visible_debuff:0'})])
        self.assertEqual(self.ids(order), ['enemy:0', 'enemy:2', 'enemy:1'])
        # The boundary is inclusive; above it the defense break still leads.
        self.assertEqual(kill_order([enemy(0, .30), enemy(1, .9, debuffs={'defense_break'})])[0].id, 'enemy:0')
        self.assertEqual(kill_order([enemy(0, .31), enemy(1, .9, debuffs={'defense_break'})])[0].id, 'enemy:1')

    def test_low_hp_invincible_is_still_skipped_user_20261120(self):
        order = kill_order([enemy(0, .1, buffs={'invincible'}), enemy(1, .9, debuffs={'defense_break'}), enemy(2, .8)])
        self.assertEqual(self.ids(order), ['enemy:1', 'enemy:2', 'enemy:0'])
        order = kill_order([enemy(0, .1, buffs={'defend'}), enemy(1, .25), enemy(2, .8)])
        self.assertEqual(order[0].id, 'enemy:1')

    def test_invincible_defense_broken_enemy_is_not_preferred(self):
        order = kill_order([enemy(0, .3, buffs={'invincible'}, debuffs={'defense_break'}), enemy(1, .9)])
        self.assertEqual(order[0].id, 'enemy:1')

    def test_all_invincible_uses_the_same_order(self):
        everyone = [enemy(0, .2, buffs={'invincible'}), enemy(1, .6, buffs={'invincible'}, debuffs={'defense_break'}),
                    enemy(2, .1, buffs={'invincible'}), enemy(3, .5, buffs={'invincible'})]
        self.assertEqual(self.ids(kill_order(everyone)), ['enemy:2', 'enemy:0', 'enemy:1', 'enemy:3'])

    def test_focus_is_kept_only_when_effectively_tied(self):
        units = [enemy(0, .40, uid='a'), enemy(1, .39, uid='b'), enemy(2, .10, uid='c')]
        self.assertEqual(focus_target_order(units, {'target_uid': 'a'})[0].id, 'enemy:2')  # nearly dead wins
        units = [enemy(0, .40, uid='a'), enemy(1, .39, uid='b')]
        self.assertEqual(focus_target_order(units, {'target_uid': 'a'})[0].id, 'enemy:0')  # within 2%: keep
        units = [enemy(0, .40, uid='a', buffs={'invincible'}), enemy(1, .90, uid='b')]
        self.assertEqual(focus_target_order(units, {'target_uid': 'a'})[0].id, 'enemy:1')


class StatusIconTemplateTests(unittest.TestCase):
    def test_named_icon_templates_load(self):
        icons = StatusIcons()
        self.assertIn('defense_break', icons.cores)
        self.assertIn('invincible', icons.cores)

    def test_template_tiles_match_themselves_and_not_each_other(self):
        icons = StatusIcons()
        # Paint each 48px template into a 1000x562 frame at a status-grid cell above a fake bar.
        for name, other in (('defense_break', 'invincible'), ('invincible', 'defense_break')):
            frame = Image.new('RGB', (1000, 562), (40, 40, 40))
            tile = Image.open(ROOT / 'profiles/templates/world_arena' / f'status_{name}.png').convert('RGB').resize((24, 24))
            bar = (300, 200, 80, 6)
            frame.paste(tile, (bar[0] - 4, bar[1] - 28))
            found = icons.scan(frame.resize((1920, 1080), Image.Resampling.LANCZOS), bar)
            kind = 'debuffs' if name == 'defense_break' else 'buffs'
            self.assertIn(name, found[kind])
            self.assertNotIn(other, found['buffs'] | found['debuffs'])


class LiveFrameStatusTests(unittest.TestCase):
    def test_invincible_is_assigned_only_to_the_enemy_wearing_it(self):
        from rta_local.status_effects import DebuffReader
        raw = Image.open(ROOT / 'evidence/draft-variant-20261108/status-invincible-one-enemy.jpg').convert('RGB')
        im = np.asarray(raw.resize((1000, 562), Image.Resampling.LANCZOS))
        bars = [(601, 84), (276, 96), (447, 106)]   # right, left (invincible), middle (DOT + slow)
        targets = [{'id': f'enemy:{i}', 'side': 'enemy', 'point': [x + 30, y + 85]} for i, (x, y) in enumerate(bars)]
        out = {u['id']: u for u in DebuffReader().read(im, targets, raw=raw)}
        # 2026-11-25 design 25 §14: all statuses are read now and the wings tile is IMMUNITY (official
        # icons; soul protection is wings + cross). Screen: invincible + immunity + haste / haste / DOT + haste.
        self.assertEqual(sorted(out['enemy:1']['buffs']), ['immunity', 'invincible', 'speed_up'])
        self.assertEqual(out['enemy:0']['buffs'], ['speed_up'])
        self.assertEqual(out['enemy:2']['buffs'], ['speed_up'])
        self.assertIn('dot', out['enemy:2']['debuffs'])
        self.assertNotIn('defense_break', out['enemy:2']['debuffs'])


if __name__ == '__main__':
    unittest.main()
