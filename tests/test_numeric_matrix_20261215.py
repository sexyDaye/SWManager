"""2026-12-15 design 41: digit ranking by one matrix product must equal the old per-digit loop exactly."""
import json
import unittest
from pathlib import Path

import numpy as np

from swmanager import numeric
from swmanager.numeric import bank_matrix, rank_glyph

ROOT = Path(__file__).resolve().parents[1]
BANKS = ['profiles/digits.json', 'profiles/energy-digits.json', 'profiles/recharge-digits.json',
         'profiles/templates/arena/wing_digits.json', 'profiles/templates/dungeon/building_digits.json',
         'profiles/templates/tower/digits.json', 'profiles/templates/tower/ink_digits.json',
         'profiles/templates/tower/outlined_digits.json', 'profiles/templates/tower/stage_digits.json',
         'profiles/templates/world_arena/wings-digits.json', 'profiles/templates/world_boss/counter-digits.json']


def old_rank(glyph, bank):
    scores = []
    for digit, variants in bank.items():
        patterns = np.asarray(variants, dtype=bool)
        intersections = np.logical_and(glyph, patterns).sum(axis=(1, 2))
        unions = patterns.sum(axis=(1, 2)) + np.count_nonzero(glyph) - intersections
        scores.append((float(np.max(intersections / np.maximum(1, unions))), digit))
    scores.sort(reverse=True)
    return scores


class MatrixRankTests(unittest.TestCase):
    def test_every_real_bank_matches_the_old_loop_exactly(self):
        rng = np.random.default_rng(1215)
        checked = 0
        for name in BANKS:
            path = ROOT / name
            if not path.exists():continue
            bank = {k: np.asarray(v, dtype=bool) for k, v in json.loads(path.read_text()).items() if len(v)}
            shape = next(iter(bank.values())).shape[1:]
            glyphs = [v[i] for v in bank.values() for i in range(0, len(v), max(1, len(v) // 6))]
            for g in list(glyphs):
                noisy = g.copy(); flip = rng.random(shape) < .08; noisy[flip] = ~noisy[flip]; glyphs.append(noisy)
            glyphs += [rng.random(shape) < .3 for _ in range(20)] + [np.zeros(shape, bool), np.ones(shape, bool)]
            for g in glyphs:
                self.assertEqual(rank_glyph(g, bank_matrix(bank)), old_rank(g, bank), name)
                checked += 1
        self.assertGreater(checked, 500)

    def test_cache_is_bounded_and_follows_bank_changes(self):
        bank = {'1': np.ones((2, 32, 20), bool), '2': np.zeros((1, 32, 20), bool)}
        first = bank_matrix(bank)
        self.assertIs(bank_matrix(bank), first)
        bank['3'] = np.ones((1, 32, 20), bool)
        self.assertEqual(bank_matrix(bank)[0], ['1', '2', '3'])
        for _ in range(200):bank_matrix({'1': np.ones((1, 32, 20), bool)})
        self.assertLessEqual(len(numeric._BANKS), 64)


if __name__ == '__main__':unittest.main()
