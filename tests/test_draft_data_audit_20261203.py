"""설계 34 §7.13 (사용자 2026-12-03 "데이터 분석이나 처리가 이상하면 절대 안 돼") — 리플레이 드래프트 데이터 정확도.

1. 리플레이 판독기가 실전 판독(identify)과 같은 동점 규칙(resolve)을 씀: 같은 그림의 다른 속성은 색으로, 그림이 같은 쌍은
   월드아레나 픽률 높은 쪽으로, 가를 수 없으면 None(그 판은 기록하지 않음).
2. identify()의 결과는 resolve 도입 전과 같음.
3. 픽 화면 검증(qa-native/draft-audit-20261203 A1)으로 확인한 칸 위치 → 픽 번호 대응이 extract.py에 그대로 있음.
실제 런타임 파일은 쓰지 않음.
"""
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

from rta_local import portraits

ROOT = Path(__file__).resolve().parents[1]


class Resolve(unittest.TestCase):
    def test_clear_winner(self):
        ranked = [(.97, '35913', 'k', .90), (.90, '35912', 'k', .95)]
        best, rule = portraits.resolve(ranked)
        self.assertEqual((best[1], rule), ('35913', 'clear'))

    def test_colour_decides_between_elemental_variants(self):
        # 슈타르크 불(35912)이 그림 점수로 근소하게 앞서도 색이 풍(35913)에 훨씬 가까우면 풍
        ranked = [(.950, '35912', 'k', .80), (.945, '35913', 'k', .97)]
        best, rule = portraits.resolve(ranked)
        self.assertEqual((best[1], rule), ('35913', 'hue'))

    def test_picture_twins_follow_world_arena_pick_rate(self):
        ranked = [(.97, '23215', 'k', .95), (.97, '23115', 'k', .95)]
        with mock.patch.object(portraits, '_picks', return_value={'23115': .05, '23215': .001}):
            best, rule = portraits.resolve(ranked)
        self.assertEqual((best[1], rule), ('23115', 'twin'))

    def test_ambiguous_is_none(self):
        ranked = [(.95, '30613', 'k', .90), (.945, '30615', 'k', .895)]
        best, rule = portraits.resolve(ranked)
        self.assertIsNone(best)
        self.assertEqual(rule, 'ambiguous')

    def test_empty(self):
        self.assertEqual(portraits.resolve([]), (None, 'none'))

    def test_identify_uses_the_same_rule(self):
        cases = [([(.97, '35913', 'k', .9), (.90, '35912', 'k', .95)], '35913'),
                 ([(.950, '35912', 'k', .80), (.945, '35913', 'k', .97)], '35913'),
                 ([(.95, '30613', 'k', .90), (.945, '30615', 'k', .895)], None),
                 ([(.70, '35913', 'k', .9)], None)]                        # below min_score
        for ranked, want in cases:
            with mock.patch.object(portraits, 'scores', return_value=ranked):
                self.assertEqual(portraits.identify(object()), want, ranked)


class Readers(unittest.TestCase):
    def test_replay_readers_use_popup_pick(self):
        # 12-03 15:5x (A6): resolve() 대신 popup_pick() — 같은 가족 변형 동점은 칸 전체 색, 나머지는 resolve
        for f in ('tools/claude/replay_watch.py', 'tools/claude/replay_drafts.py'):
            src = (ROOT / f).read_text(encoding='utf8')
            self.assertIn('from rta_local.portraits import popup_pick, scores', src, f)
            self.assertIn('best, _rule = popup_pick(crop, ranked)', src, f)
            self.assertNotIn('str(ranked[0][1])', src, f)
            self.assertIn("'reader': 'popup2'", src, f)


class PopupPick(unittest.TestCase):
    """같은 그림의 속성 변형: 얼굴 띠가 동점이면 칸 전체 색 배치(리더 배지 구석 제외)로"""

    def test_family_tie_decided_by_tile_colour(self):
        ranked = [(.950, '35912', 'k12', .95), (.948, '35913', 'k13', .94)]
        dist = {'k12': 9.0, 'k13': 4.0}
        with mock.patch.object(portraits, 'tile_distance', side_effect=lambda t, k: dist[k]):
            best, rule = portraits.popup_pick(object(), ranked)
        self.assertEqual((best[1], rule), ('35913', 'tile'))

    def test_small_colour_margin_falls_back_to_resolve(self):
        ranked = [(.950, '35912', 'k12', .80), (.948, '35913', 'k13', .97)]
        dist = {'k12': 4.1, 'k13': 4.0}
        with mock.patch.object(portraits, 'tile_distance', side_effect=lambda t, k: dist[k]):
            best, rule = portraits.popup_pick(object(), ranked)
        self.assertEqual((best[1], rule), ('35913', 'hue'))

    def test_other_family_tie_is_resolve(self):
        ranked = [(.97, '23215', 'a', .95), (.97, '23115', 'b', .95)]
        with mock.patch.object(portraits, 'tile_distance', side_effect=AssertionError('not a family tie')), \
                mock.patch.object(portraits, '_picks', return_value={'23115': .05}):
            best, rule = portraits.popup_pick(object(), ranked)
        self.assertEqual((best[1], rule), ('23115', 'twin'))

    def test_twin_only_for_identical_pictures(self):
        # 12-03 18:4x: 이노스케 물/풍은 얼굴 띠가 같아 resolve()가 그림 쌍으로 잡음 — 아이콘이 다르면 판단 못 함
        self.assertTrue(portraits.same_picture('23215', '23115'))
        self.assertFalse(portraits.same_picture('32111', '32113'))
        ranked = [(.9697, '32111', 'a', .7388), (.969, '32115', 'b', .634), (.9689, '32113', 'c', .7394)]
        with mock.patch.object(portraits, 'tile_distance', return_value=None):
            self.assertEqual(portraits.popup_pick(object(), ranked), (None, 'ambiguous'))
        with mock.patch.object(portraits, 'same_picture', return_value=True), \
                mock.patch.object(portraits, 'tile_distance', return_value=None), \
                mock.patch.object(portraits, '_picks', return_value={'32113': .05}):
            self.assertEqual(portraits.popup_pick(object(), ranked)[1], 'twin')

    def test_darkened_banned_tile_never_uses_colour(self):
        import numpy as np
        dark = np.full((80, 80, 3), 40, np.uint8)               # 밴 칸: 어둡고 채도 없음
        ranked = [(.950, '35912', 'k12', .80), (.948, '35913', 'k13', .97)]
        with mock.patch.object(portraits, 'tile_distance', side_effect=AssertionError('colour on a banned tile')):
            best, rule = portraits.popup_pick(dark, ranked)
        self.assertEqual(rule, 'hue')

    def test_eye_checked_real_tiles(self):
        # qa-native/draft-audit-20261203/variant/dis-*.png 눈 확인(배경·옷 색): 기록(scores 1등)이 틀린 칸과 리더 배지 칸
        import sys
        sys.path.insert(0, str(ROOT / 'tools/ml'))
        import numpy as np
        import replay_reread as rr
        cases = [('248a76f4b5fa', 'left', 4, '32214'),   # 젠이츠 빛(청록 배경) — 기록 암
                 ('f65f924e6f0a', 'left', 4, '30613'),   # 노바라 풍(보라 배경·초록 옷) — 기록 암
                 ('388336a7632c', 'left', 1, '35913'),   # 슈타르크 풍(노란 배경) — 기록 불
                 ('4fb2d6337b32', 'left', 0, '30512'),   # 메구미 불(빨간 옷) — 기록 풍
                 ('95f39f093ee6', 'left', 0, '16813'),   # 손행자 풍, 빨간 리더 배지(배지 가리기 전 불로 틀림)
                 ('8134eec82507', 'left', 0, '35915'),   # 슈타르크 암 — 얼굴 색 규칙은 물로 틀림
                 ('8fd8c5777a0b', 'right', 1, '16815'),  # 손행자 암 — 얼굴 색 규칙은 불로 틀림
                 ('e7c59dcef80e', 'right', 4, None)]     # 이노스케 물(파란 배경) — 그림 쌍 규칙이 풍으로 틀림 → 판단 못 함
        n = 0
        for key, side, i, want in cases:
            im, dy = rr.image(key)
            if im is None:
                continue
            x, y = (rr.LEFT if side == 'left' else rr.RIGHT)[i]
            tile = np.ascontiguousarray(im[y + dy - 40:y + dy + 40, x - 40:x + 40])
            best, rule = portraits.popup_pick(tile, portraits.scores(tile))
            self.assertEqual(str(best[1]) if best else None, want, (key, side, i, rule))
            n += 1
        if not n:
            self.skipTest('popup images not kept here')


class PickOrderCheck(unittest.TestCase):
    """tools/ml/pick_order.py — 녹화마다 픽 화면 채워지는 순서 상시 검사(설계 34 §7.13 B)"""

    def frames(self, d, order):
        import numpy as np
        from PIL import Image
        import pick_order as po
        ref = np.asarray(Image.open(po.REF).convert('RGB')).copy()
        Image.fromarray(ref).save(Path(d) / 'f00000.jpg')
        im, n = ref.copy(), 1
        for group in order:
            for k in group:
                x, y = po.SLOTS[k]
                im[y - 25:y + 25, x - 25:x + 25] = (220, 40, 200)
            for _ in range(14):
                Image.fromarray(im).save(Path(d) / ('f%05d.jpg' % n)); n += 1

    def test_expected_mirror_and_late_start(self):
        import sys
        import tempfile
        sys.path.insert(0, str(ROOT / 'tools/ml'))
        import pick_order as po
        if not po.REF.exists():
            self.skipTest('no reference')
        with tempfile.TemporaryDirectory() as d:
            self.frames(d, po.EXPECTED)
            self.assertEqual(po.check(d), {'status': 'ok', 'first': 'L0'})
        with tempfile.TemporaryDirectory() as d:
            self.frames(d, [['R0'], ['La', 'Lc'], ['Ra', 'Rc'], ['Lb', 'Ld'], ['Rb', 'Rd'], ['L0']])
            self.assertEqual(po.check(d)['status'], 'order_bad')
        with tempfile.TemporaryDirectory() as d:
            self.frames(d, po.EXPECTED)
            (Path(d) / 'f00000.jpg').unlink()                     # 녹화가 픽 도중에 시작
            for f in sorted(Path(d).glob('f*.jpg'))[:20]:
                f.unlink()
            self.assertEqual(po.check(d), {'status': 'unknown', 'why': 'not_pick_screen_start'})

    def test_extract_checks_before_delete_and_reply_table_skips_bad(self):
        ex = (ROOT / 'tools/ml/extract.py').read_text(encoding='utf8')
        self.assertIn("r['pick_check'] = pick_check(video0)", ex)
        self.assertLess(ex.index("r['pick_check'] = pick_check(video0)"), ex.index('shutil.rmtree(video)'))
        rp = (ROOT / 'tools/ml/response_pick.py').read_text(encoding='utf8')
        self.assertIn("(r.get('pick_check') or {}).get('status') == 'order_bad'", rp)


class PickOrderLayout(unittest.TestCase):
    def test_extract_mapping_matches_the_verified_pick_screen(self):
        # 78/78 녹화: 1픽 왼쪽 단독 · 2·3 오른쪽 안쪽 · 4·5 왼쪽 바깥 · 6·7 오른쪽 바깥 · 8·9 왼쪽 안쪽 · 10 오른쪽 단독
        # 팝업 칸(replay_watch LEFT/RIGHT): 왼쪽 [0]단독 [1]위·바깥 [2]위·안쪽 [3]아래·바깥 [4]아래·안쪽,
        #                               오른쪽 [0]단독 [1]위·안쪽 [2]위·바깥 [3]아래·안쪽 [4]아래·바깥
        spec = importlib.util.spec_from_file_location('extract_t', ROOT / 'tools/ml/extract.py')
        ex = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ex)
        self.assertEqual(ex.LEFT_PICK_NO, {0: 1, 1: 4, 3: 5, 2: 8, 4: 9})
        self.assertEqual(ex.RIGHT_PICK_NO, {1: 2, 3: 3, 2: 6, 4: 7, 0: 10})
        d = ex.draft_of([{'cid': str(i)} for i in range(5)], [{'cid': str(10 + i)} for i in range(5)], 'win')
        self.assertEqual([c for _, _, c in d['order']], ['0', '11', '13', '1', '3', '12', '14', '2', '4', '10'])
        self.assertTrue(d['first_won'])


if __name__ == '__main__':
    unittest.main()
