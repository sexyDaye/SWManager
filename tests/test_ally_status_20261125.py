"""Design 25 §14 (2026-11-25 user: "남은것도 진행"): our own monsters' buffs/debuffs are read from the
ally status strips (real frames), each icon owned by its nearest HP bar, and feed care skills / power."""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from rta_local.status_catalog import unit_fields
from rta_local.status_effects import StatusIcons
from swmanager.wa_threat_live import ThreatPublisher, availability
from swmanager.world_arena_adapter import WorldScreenAdapter

FIX = Path(__file__).resolve().parent / 'fixtures/ally-status-20261125'


def read(name):
    img = Image.open(FIX / name).convert('RGB')
    units = WorldScreenAdapter.health(img)
    found = StatusIcons().scan_units(img, [tuple(u['bar']) for u in units])
    return [(sorted(f['buffs']), sorted(f['debuffs'])) for f in found]


class AllyStrips(unittest.TestCase):
    def test_silence_stun_brand_and_no_neighbour_leak(self):
        got = read('match18-current.jpg')
        self.assertEqual(got[0], ([], ['attack_break', 'brand']))
        self.assertEqual(got[1], ([], ['brand', 'cleanse_block', 'silence', 'stun']))
        self.assertEqual(got[2], ([], []))

    def test_provoke_glancing_slow_haste(self):
        self.assertEqual(read('account1-match5-turn.jpg')[0], (['speed_up'], ['glancing', 'provoke', 'slow']))

    def test_stun_defense_break_dot(self):
        self.assertEqual(read('account1-covered-arrows-hp.jpg')[2], ([], ['defense_break', 'dot', 'stun']))


class Effects(unittest.TestCase):
    def test_flags_for_care_skills(self):
        f = unit_fields({'immunity'}, {'unrecoverable', 'cleanse_block', 'stun'})
        self.assertTrue(f['immunity'] and f['heal_blocked'] and f['cleanse_blocked'])
        self.assertIn('Stun', f['debuffs'])                  # planner's HARD_CC name

    def test_stunned_team_lowers_power_and_is_logged(self):
        root = Path(tempfile.mkdtemp())
        (root / 'data-runtime').mkdir()
        p = ThreatPublisher('account2', root)
        t = [{'side': 'enemy', 'uid': 'u0', 'id': 'enemy:0', 'point': [600, 200], 'hp': .8}]
        e = [{'uid': 'u0', 'com2us_id': '25313', 'buffs': []}]
        p.update('m1', 1, '15713', t, e, [{'id': 'a0', 'hp': .9, 'debuffs': []}])
        p.update('m1', 2, '15713', t, e, [{'id': 'a0', 'hp': .9, 'debuffs': ['stun']}])
        p.flush()
        rows = [json.loads(l) for l in (root / 'data-runtime/wa-matchlog/m1.jsonl').read_text(encoding='utf8').splitlines()]
        self.assertLess(rows[1]['power']['ours'], rows[0]['power']['ours'])
        self.assertIn('ally_debuff_gained', {ev['kind'] for ev in rows[1]['events']})
        self.assertEqual(availability([{'debuffs': ['silence']}]), .6)


if __name__ == '__main__':
    unittest.main()
