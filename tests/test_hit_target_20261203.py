"""설계 34 §7.15 B1 (2026-12-03): 녹화 프레임의 피격 표시(테두리 있는 노랑 글자)로 단일 대상 공격의 대상 찾기.

합성 프레임(1000x562)으로 확인:
- 턴 시작 뒤 한 적의 체력바 아래에 테두리 있는 노랑 글자가 잠깐 뜨면 그 적이 대상
- 무작위 다중 공격 스킬(아야 2스킬)·광역은 판단하지 않음
- 두 적에 같은 크기로 뜨면(여백 부족) 판단하지 않음
- 스킬 연출 확대 화면(체력바가 집 자리에 없는 프레임)의 글자는 쓰지 않음
- 계속 떠 있는 것(오라)은 (최대 − 중앙값)이라 대상이 되지 않음
- 죽은 적은 후보에서 빠짐
"""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'ml'))
import hit_target as HT  # noqa: E402

AYA = '31213'          # 1스킬 단일 대상, 2스킬 '적 대상과 무작위 적 3명'
SLOTS = {'bottom:0': {'cid': AYA, 'x': 100}, 'bottom:1': {'cid': 'b1', 'x': 280}, 'bottom:2': {'cid': 'b2', 'x': 500},
         'bottom:3': {'cid': 'b3', 'x': 740}, 'top:0': {'cid': 'e0', 'x': 760}, 'top:1': {'cid': 'e1', 'x': 600},
         'top:2': {'cid': 'e2', 'x': 440}, 'top:3': {'cid': 'e3', 'x': 280}}
Y = {'bottom': 300, 'top': 90}


def bars(shift=0):
    return [[k.split(':')[0], v['x'] + shift, Y[k.split(':')[0]] + shift, 84] for k, v in SLOTS.items()]


def text_on(a, slot):
    """체력바 아래 30 px에 진한 테두리 + 노랑 칠 글자 덩어리"""
    side = slot.split(':')[0]
    x, y = SLOTS[slot]['x'] + 20, Y[side] + 30
    a[y:y + 24, x:x + 44] = (20, 20, 20)
    a[y + 2:y + 22, x + 2:x + 42] = (250, 200, 30)


class HitTarget(unittest.TestCase):
    def run_case(self, frames, slot='1', turns=None, alive=None):
        """frames: [(t, image, shift)] — 첫 프레임이 턴 시작 직전"""
        with tempfile.TemporaryDirectory() as d:
            rows = []
            for i, (t, a, shift) in enumerate(frames):
                fn = 'f%05d.png' % i
                Image.fromarray(a.astype(np.uint8)).save(Path(d) / fn)
                rows.append({'t': t, 'frame': fn, 'bars': bars(shift)})
            turns = turns or [{'t': 10.0, 'actor': AYA, 'slot': slot, 'passive': False},
                              {'t': 11.5, 'actor': 'e0', 'slot': '1', 'passive': False}]
            return HT.targets('k', SLOTS, rows, d, turns, alive=alive)

    def blank(self):
        return np.full((562, 1000, 3), 100, np.uint8)

    def frames_with(self, *slots, shift_text=0):
        base = self.blank()
        hit = self.blank()
        for s in slots:
            text_on(hit, s)
        return [(9.9, base, 0), (10.4, self.blank(), 0), (10.6, hit, shift_text), (10.8, self.blank(), 0), (11.0, self.blank(), 0)]

    def test_outlined_yellow_text_marks_the_target(self):
        got = self.run_case(self.frames_with('top:1'))
        self.assertEqual(list(got), [0])
        self.assertEqual(got[0][0], 'e1')

    def test_random_multi_target_skill_is_not_judged(self):
        self.assertEqual(self.run_case(self.frames_with('top:1'), slot='2'), {})

    def test_tie_is_not_judged(self):
        self.assertEqual(self.run_case(self.frames_with('top:1', 'top:3')), {})

    def test_zoomed_frame_is_ignored(self):
        # 체력바가 모두 40 px 밀린 프레임(연출 확대) — 집 자리 아님
        self.assertEqual(self.run_case(self.frames_with('top:1', shift_text=40)), {})

    def test_persistent_aura_is_not_a_hit(self):
        base = self.blank()
        aura = self.blank(); text_on(aura, 'top:2')         # 턴 내내 떠 있음(시작 직전엔 없었음)
        hit = aura.copy(); text_on(hit, 'top:1')
        got = self.run_case([(9.9, base, 0), (10.4, aura, 0), (10.6, hit, 0), (10.8, aura, 0), (11.0, aura, 0)])
        self.assertEqual(got[0][0], 'e1')

    def test_dead_enemy_is_not_a_candidate(self):
        got = self.run_case(self.frames_with('top:1'), alive=lambda c, t: c != 'e1')
        self.assertNotIn(0, {i for i, (c, _) in got.items() if c == 'e1'})

    def test_window_ends_shortly_after_next_turn(self):
        base = self.blank()
        late = self.blank(); text_on(late, 'top:1')          # 다음 턴(11.5) + 0.5 s — 다음 턴의 피격
        got = self.run_case([(9.9, base, 0), (10.4, self.blank(), 0), (11.0, self.blank(), 0), (12.0, late, 0)])
        self.assertEqual(got, {})


class Wiring(unittest.TestCase):
    def test_extract_carries_popup_target(self):
        import importlib.util
        import types
        spec = importlib.util.spec_from_file_location('extract_b1', ROOT / 'tools/ml/extract.py')
        ex = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ex)
        fake = types.ModuleType('turns')
        fake.build = lambda rec, acts: [
            {'t': 10.0, 'side': 'bottom', 'actor': AYA, 'slot': '1', 'how': 'bar', 'ready': ['1'], 'damage': {},
             'new_debuffs': {}, 'target': 'e1', 'target_how': 'popup', 'target_score': .01},
            {'t': 11.5, 'side': 'top', 'actor': 'e0', 'slot': '1', 'how': 'bar', 'ready': ['1'], 'damage': {'b1': .1},
             'new_debuffs': {}}]
        old = sys.modules.get('turns')
        sys.modules['turns'] = fake
        try:
            team = lambda cids: [{'cid': c} for c in cids]
            rec = {'key': 'zz-no-such-key', 'left': team([AYA, 'b1', 'b2', 'b3', 'x']), 'right': team(['e0', 'e1', 'e2', 'e3', 'y']),
                   'left_result': 'win', 'layout_ok': True,
                   'slots': {k: dict(v, hp=[[9.0, 1.0], [12.0, 1.0]]) for k, v in SLOTS.items()}}
            b = ex.build_battle(rec, [])
        finally:
            if old is None:
                sys.modules.pop('turns', None)
            else:
                sys.modules['turns'] = old
        self.assertEqual(b['turns_v'], 2)
        self.assertEqual((b['turns'][0]['target'], b['turns'][0]['target_how']), ('e1', 'popup'))
        self.assertNotIn('target', b['turns'][1])

    def test_turns_and_train_use_popup_target(self):
        tu = (ROOT / 'tools/ml/turns.py').read_text(encoding='utf8')
        self.assertIn("hit_target.targets(key, rec['slots'], log_rows, REC / key, turns, alive=alive)", tu)
        self.assertIn("print('hit target failed', key, exc, flush=True)", tu)       # 실패해도 추출 계속
        tr = (ROOT / 'tools/ml/train.py').read_text(encoding='utf8')
        self.assertIn("if B1_ON and t.get('target'):", tr)
        self.assertLess(tr.index("if B1_ON and t.get('target'):"), tr.index("elif len(t['damage']) == 1:"))


if __name__ == '__main__':
    unittest.main()
