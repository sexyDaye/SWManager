"""설계 34 §7.13 A3/A6 — tools/ml/replay_reread.py (예전 판독 기록을 사진으로 다시 읽어 고침). 임시 폴더만 씀(실제 런타임 X).

1. rewrite(): 수집기가 한 줄씩 덧붙이는 파일 — 다시 쓰는 도중 붙은 줄도 잃지 않음
2. fix_record(): 같은 칸의 cid·이름만, slots는 그 줄(왼쪽=bottom, 오른쪽=top)만
3. patch_derived(): 드래프트만 있는 판은 다시 만들고, 전투 기록은 바뀐 cid가 그 판에 한 번만 나올 때만 치환, 아니면 학습에서 뺌
4. verdicts(): 사진 없는 판은 오판이 잦은 가족(3% 이상, 2칸 이상)이 있을 때만 unverifiable
5. excluded_keys(): ambiguous / unverifiable / 치환 불가 → extract.py가 학습 기록을 만들지 않음
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/ml'))
import replay_reread as rr  # noqa: E402


def team(cids, banned=None):
    return [{'cid': c, 'name': c, 'banned': i == banned, 'leader': False} for i, c in enumerate(cids)]


class Rewrite(unittest.TestCase):
    def test_lines_appended_meanwhile_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'replay-focus.jsonl'
            p.write_text('\n'.join(json.dumps({'key': 'k%d' % i, 'v': 0}) for i in range(3)) + '\n', encoding='utf8')
            calls = []

            def fix(r):
                if not calls:            # a collector appends while the file is being rewritten
                    with open(p, 'a', encoding='utf8') as fh:
                        fh.write(json.dumps({'key': 'new', 'v': 0}) + '\n')
                calls.append(r['key'])
                r['v'] = 1
                return r
            rr.rewrite(p, fix)
            rows = [json.loads(l) for l in p.read_text(encoding='utf8').splitlines()]
            self.assertEqual([r['key'] for r in rows], ['k0', 'k1', 'k2', 'new'])
            self.assertEqual([r['v'] for r in rows], [1, 1, 1, 0])
            self.assertEqual(sorted(x.name for x in Path(d).iterdir()), ['replay-focus.jsonl'])


class FixRecord(unittest.TestCase):
    def test_only_the_read_slot_changes(self):
        r = {'key': 'a', 'left': team(['35912', '1', '2', '3', '4']), 'right': team(['35912', '5', '6', '7', '8']),
             'slots': {'bottom:0': {'cid': '35912'}, 'top:0': {'cid': '35912'}}}
        row = {'image': True, 'status': 'variant', 'fixes': [{'side': 'left', 'idx': 0, 'from': '35912', 'to': '35913'}]}
        out = rr.fix_record(r, row)
        self.assertEqual(out['left'][0]['cid'], '35913')
        self.assertEqual(out['left'][0]['reread_from'], '35912')
        self.assertEqual(out['right'][0]['cid'], '35912')          # mirror on the other side stays
        self.assertEqual(out['slots'], {'bottom:0': {'cid': '35913'}, 'top:0': {'cid': '35912'}})
        self.assertEqual(out['reader'], 'resolve-reread')

    def test_no_image_marked(self):
        out = rr.fix_record({'key': 'b', 'left': [], 'right': []}, {'image': False, 'status': 'unverifiable'})
        self.assertEqual((out['reader'], out['reread']), ('top1-noimage', 'unverifiable'))


class PatchDerived(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        base = Path(self.d.name)
        self.p = [mock.patch.object(rr, 'REPLAYS', base / 'replays'), mock.patch.object(rr, 'EXCLUDED', base / 'excl')]
        for x in self.p:
            x.start()
        rr.REPLAYS.mkdir()

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.d.cleanup()

    def write(self, key, d):
        (rr.REPLAYS / (key + '.json')).write_text(json.dumps(d), encoding='utf8')

    def battle(self, first, second):
        return {'key': 'b', 'kind': 'battle', 'draft': {'first': [{'pick_no': 1, 'cid': c} for c in first],
                                                        'second': [{'pick_no': 2, 'cid': c} for c in second],
                                                        'order': [[1, 'first', first[0]]]},
                'turns': [{'actor': first[0], 'state': {first[0]: {'side': 'first'}}}]}

    def test_battle_record_string_patch(self):
        self.write('b', self.battle(['35912', '1'], ['2', '3']))
        fix = {'fixes': [{'side': 'left', 'idx': 0, 'from': '35912', 'to': '35913'}]}
        self.assertEqual(rr.patch_derived('b', fix, {}, 'variant'), 'patched')
        s = (rr.REPLAYS / 'b.json').read_text(encoding='utf8')
        self.assertNotIn('35912', s)
        self.assertEqual(s.count('35913'), 4)

    def test_mirror_is_excluded_not_guessed(self):
        self.write('b', self.battle(['35912', '1'], ['35912', '3']))
        fix = {'fixes': [{'side': 'left', 'idx': 0, 'from': '35912', 'to': '35913'}]}
        self.assertEqual(rr.patch_derived('b', fix, {}, 'variant'), 'excluded')
        self.assertTrue((rr.EXCLUDED / 'b.json').exists())
        self.assertFalse((rr.REPLAYS / 'b.json').exists())

    def test_draft_only_rebuilt_from_fixed_record(self):
        self.write('d', {'key': 'd', 'kind': 'draft', 'draft': {}, 'turns': []})
        rec = {'left': team(['35913', '1', '2', '3', '4']), 'right': team(['5', '6', '7', '8', '9']), 'left_result': 'win'}
        fix = {'fixes': [{'side': 'left', 'idx': 0, 'from': '35912', 'to': '35913'}]}
        self.assertEqual(rr.patch_derived('d', fix, rec, 'variant'), 'rebuilt')
        d = json.loads((rr.REPLAYS / 'd.json').read_text(encoding='utf8'))['draft']
        self.assertEqual(d['first'][0]['cid'], '35913')
        self.assertTrue(d['first_won'])

    def test_unverifiable_moved_out(self):
        self.write('u', {'key': 'u', 'kind': 'draft', 'draft': {}, 'turns': []})
        self.assertEqual(rr.patch_derived('u', {'fixes': []}, {}, 'unverifiable'), 'excluded')


class Verdicts(unittest.TestCase):
    def test_only_often_misread_families_make_imageless_matches_unverifiable(self):
        recs = {'i%d' % i: {'key': 'i%d' % i, 'left': team(['35913', '11111', '2', '3', '4']), 'right': team(['5', '6', '7', '8', '9'])}
                for i in range(20)}
        recs['n1'] = {'key': 'n1', 'left': team(['35912', '2', '3', '4', '5']), 'right': team(['6', '7', '8', '9', '10'])}
        recs['n2'] = {'key': 'n2', 'left': team(['11112', '2', '3', '4', '5']), 'right': team(['6', '7', '8', '9', '10'])}
        led = {k: {'key': k, 'image': True, 'status': 'same', 'fixes': []} for k in recs if k.startswith('i')}
        for k in ('i0', 'i1'):           # 슈타르크 2/20 = 10 % 고침 → 오판 잦은 가족
            led[k] = {'key': k, 'image': True, 'status': 'variant', 'fixes': [{'side': 'left', 'idx': 0, 'from': '35912', 'to': '35913'}]}
        led['i2'] = {'key': 'i2', 'image': True, 'status': 'variant', 'fixes': [{'side': 'left', 'idx': 1, 'from': '11112', 'to': '11111'}]}
        led['n1'] = {'key': 'n1', 'image': False, 'status': 'no_image'}
        led['n2'] = {'key': 'n2', 'image': False, 'status': 'no_image'}
        with mock.patch.object(rr, 'records', return_value=recs):
            st, fams = rr.verdicts(led)
        self.assertEqual(set(fams), {'3591'})        # 1111 고친 칸 1개뿐 → 아님
        self.assertEqual((st['n1'], st['n2']), ('unverifiable', 'no_image'))

    def test_excluded_keys(self):
        rows = [{'key': 'a', 'status': 'ambiguous'}, {'key': 'b', 'status': 'same'}, {'key': 'c', 'status': 'variant',
                'derived': 'excluded'}, {'key': 'd', 'status': 'unverifiable'}]
        with mock.patch.object(rr, 'ledger', return_value={r['key']: r for r in rows}):
            self.assertEqual(rr.excluded_keys(), {'a', 'c', 'd'})


class ApplyEndToEnd(unittest.TestCase):
    """임시 런타임에서 장부 → 원본·학습 기록 반영, 그리고 다시 판정(제외 풀림·그림 쌍)이 되풀이 적용 가능한지"""

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        rt = Path(self.d.name)
        (rt / 'ml' / 'replays').mkdir(parents=True)
        self.p = [mock.patch.object(rr, 'RT', rt), mock.patch.object(rr, 'LEDGER', rt / 'ml' / 'replay-reread.jsonl'),
                  mock.patch.object(rr, 'REPLAYS', rt / 'ml' / 'replays'), mock.patch.object(rr, 'EXCLUDED', rt / 'ml' / 'excl')]
        for x in self.p:
            x.start()
        self.rt = rt

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.d.cleanup()

    def put(self, recs, ledger):
        (self.rt / 'replay-focus.jsonl').write_text(''.join(json.dumps(r) + chr(10) for r in recs), encoding='utf8')
        (self.rt / 'replay-drafts.jsonl').write_text('', encoding='utf8')
        rr.LEDGER.write_text(''.join(json.dumps(r) + chr(10) for r in ledger), encoding='utf8')
        for r in recs:
            (rr.REPLAYS / (r['key'] + '.json')).write_text(json.dumps(
                {'key': r['key'], 'kind': 'draft', 'draft': {}, 'turns': []}), encoding='utf8')

    def rec(self, key, left):
        return {'key': key, 'left': team(left), 'right': team(['5', '6', '7', '8', '9'], banned=4), 'left_result': 'win'}

    def test_variant_twin_and_unverifiable(self):
        # 사진 판 i0..i9: 노바라(3061x) 2칸 고침(20%) → 오판 잦은 가족, i9: 그림 쌍 23215 → 23115
        recs = [self.rec('i%d' % i, ['30615' if i < 2 else '1', '2', '3', '4', '11']) for i in range(9)]
        recs.append(self.rec('i9', ['23215', '2', '3', '4', '11']))
        recs += [self.rec('n1', ['30612', '2', '3', '4', '11']),     # 사진 없음 + 노바라 → 제외
                 self.rec('n2', ['23215', '2', '3', '4', '11']),     # 사진 없음 + 그림 쌍 → 23115로
                 self.rec('n3', ['1', '2', '3', '4', '11'])]         # 사진 없음, 해당 없음 → 그대로
        led = [{'key': 'i%d' % i, 'image': True, 'status': 'same', 'fixes': []} for i in range(2, 9)]
        led += [{'key': 'i%d' % i, 'image': True, 'status': 'variant',
                 'fixes': [{'side': 'left', 'idx': 0, 'from': '30615', 'to': '30613', 'rule': 'tile'}]} for i in range(2)]
        led += [{'key': 'i9', 'image': True, 'status': 'variant',
                 'fixes': [{'side': 'left', 'idx': 0, 'from': '23215', 'to': '23115', 'rule': 'twin'}]}]
        led += [{'key': k, 'image': False, 'status': 'no_image'} for k in ('n1', 'n2', 'n3')]
        self.put(recs, led)
        res = rr.apply()
        self.assertEqual(res['applied'], 13)
        out = {r['key']: r for r in rr.jl(self.rt / 'replay-focus.jsonl')}
        self.assertEqual(out['i0']['left'][0]['cid'], '30613')
        self.assertEqual(out['n2']['left'][0]['cid'], '23115')
        self.assertEqual(out['n1'].get('reread'), 'unverifiable')
        self.assertEqual(out['n3']['left'][0]['cid'], '1')
        self.assertEqual({r['reader'] for r in out.values()}, {'resolve-reread', 'top1-noimage'})
        self.assertEqual(rr.excluded_keys(), {'n1'})
        self.assertTrue((rr.EXCLUDED / 'n1.json').exists())
        d = json.loads((rr.REPLAYS / 'n2.json').read_text(encoding='utf8'))['draft']
        self.assertEqual(d['first'][0]['cid'], '23115')
        # 두 번째 적용: 할 일 없음
        self.assertEqual(rr.apply()['applied'], 0)
        # 판정이 바뀜(노바라 고친 칸 기록이 사라졌다고 가정) → n1 제외가 풀리고 학습 기록이 되돌아옴
        rows = [json.loads(l) for l in rr.LEDGER.read_text(encoding='utf8').splitlines()]
        for r in rows:
            if r['key'] in ('i0', 'i1'):
                r['fixes'] = []
                r['status'] = r['scan_status'] = 'same'
        rr.LEDGER.write_text(''.join(json.dumps(r) + chr(10) for r in rows), encoding='utf8')
        self.assertEqual(rr.apply()['applied'], 1)
        out = {r['key']: r for r in rr.jl(self.rt / 'replay-focus.jsonl')}
        self.assertNotIn('reread', out['n1'])
        self.assertTrue((rr.REPLAYS / 'n1.json').exists())
        self.assertEqual(rr.excluded_keys(), set())


class FalseTwinRevert(ApplyEndToEnd):
    """12-03 18:4x: 이노스케 물(32111)을 그림 쌍 규칙이 풍(32113)으로 바꾸고 twin_map이 사진 없는 판에 퍼뜨린 것을 되돌림.
    진짜 그림 쌍(23215 → 23115, 아이콘 같음)은 그대로."""

    def test_revert(self):
        from rta_local import portraits
        if not portraits.same_picture('23215', '23115') or portraits.same_picture('32111', '32113'):
            self.skipTest('portrait cache not here')
        recs = [self.rec('i0', ['32113', '2', '3', '4', '11']),                 # 사진 판, 이미 풍으로 고쳐짐
                self.rec('n1', ['32113', '23115', '3', '4', '11']),             # 사진 없는 판, 둘 다 그림 쌍 대응으로 고쳐짐
                self.rec('n2', ['1', '2', '3', '4', '11'])]
        recs[0]['left'][0]['reread_from'] = '32111'
        recs[1]['left'][0]['reread_from'] = '32111'
        recs[1]['left'][1]['reread_from'] = '23215'
        for r in recs[:2]:
            r['reader'] = 'resolve-reread' if r['key'] == 'i0' else 'top1-noimage'
        recs[2]['reader'] = 'top1-noimage'
        led = [{'key': 'i0', 'image': True, 'status': 'variant', 'derived': 'none',
                'fixes': [{'side': 'left', 'idx': 0, 'from': '32111', 'to': '32113', 'rule': 'twin'}]},
               {'key': 'i1', 'image': True, 'status': 'variant', 'derived': 'none',
                'fixes': [{'side': 'left', 'idx': 0, 'from': '23215', 'to': '23115', 'rule': 'twin'}]},
               {'key': 'n1', 'image': False, 'status': 'twin_map', 'derived': 'rebuilt',
                'fixes': [{'side': 'left', 'idx': 0, 'from': '32111', 'to': '32113', 'rule': 'twin-map'},
                          {'side': 'left', 'idx': 1, 'from': '23215', 'to': '23115', 'rule': 'twin-map'}]},
               {'key': 'n2', 'image': False, 'status': 'no_image', 'derived': 'none', 'fixes': []}]
        self.put(recs, led)
        self.assertEqual(rr.twin_map(rr.ledger()), {'23215': '23115'})          # 가짜 쌍은 대응에서 빠짐
        self.assertEqual(rr.false_twins(), {('i0', 'left', 0), ('n1', 'left', 0)})
        res = rr.apply()
        self.assertEqual(res['applied'], 2)
        out = {r['key']: r for r in rr.jl(self.rt / 'replay-focus.jsonl')}
        self.assertEqual(out['i0']['left'][0]['cid'], '32111')
        self.assertNotIn('reread_from', out['i0']['left'][0])
        self.assertEqual(out['i0']['reread'], 'ambiguous')                       # 사진으로도 판단 못 함 → 학습 제외
        self.assertEqual(out['n1']['left'][0]['cid'], '32111')
        self.assertEqual((out['n1']['left'][1]['cid'], out['n1']['left'][1]['reread_from']), ('23115', '23215'))
        self.assertNotIn('reread', out['n1'])
        self.assertEqual(rr.excluded_keys(), {'i0'})
        self.assertTrue((rr.EXCLUDED / 'i0.json').exists())
        d = json.loads((rr.REPLAYS / 'n1.json').read_text(encoding='utf8'))['draft']
        self.assertEqual([p['cid'] for p in d['first'][:2]], ['32111', '23115'])
        s = rr.summary()
        self.assertEqual(s['reverted'], 2)
        self.assertNotIn('32113→32111', dict(s['top_fixes']))
        self.assertEqual(rr.apply()['applied'], 0)                                # 되풀이해도 할 일 없음


class RepairTurns(ApplyEndToEnd):
    """12-03 18:5x: 원본을 고친 뒤 만든 전투 기록 — 상태는 새 cid(29412), 행동은 녹화 때의 예전 cid(29413), 편 None
    → 학습(train.m3)이 멈췄음. 기록 안에서 고치고, 고칠 수 없으면 학습에서 뺌."""

    def battle(self, key, units, turns):
        st = {c: {'side': s, 'hp': 1.0, 'buffs': [], 'debuffs': []} for c, s in units.items()}
        d = {'key': key, 'kind': 'battle', 'draft': {}, 'turns': [dict(t, state=st) for t in turns]}
        (rr.REPLAYS / (key + '.json')).write_text(json.dumps(d), encoding='utf8')

    def test_repair_and_clash(self):
        recs = [self.rec('b1', ['29412', '2', '3', '4', '11']), self.rec('b2', ['29412', '2', '3', '4', '11']),
                self.rec('b3', ['1', '2', '3', '4', '11'])]
        recs[0]['left'][0]['reread_from'] = '29413'
        recs[1]['left'][0]['reread_from'] = '29413'
        self.put(recs, [{'key': r['key'], 'image': True, 'status': 'variant', 'derived': 'none', 'fixes': []} for r in recs])
        self.battle('b1', {'29412': 'first', '2': 'first', '6': 'second'},
                    [{'actor': '29413', 'side': None, 'slot': '1', 'damage': {'6': 100}},
                     {'actor': '6', 'side': 'second', 'slot': '2', 'damage': {'29413': 50}}])
        self.battle('b2', {'29412': 'first', '29413': 'second'},                      # 예전 cid가 상대 팀에도 → 구분 불가
                    [{'actor': '29413', 'side': 'second', 'slot': '1', 'damage': {}},
                     {'actor': '29411', 'side': None, 'slot': '1', 'damage': {}}])
        self.battle('b3', {'1': 'first', '6': 'second'}, [{'actor': '1', 'side': 'first', 'slot': '1', 'damage': {}}])
        c = rr.repair_turns()
        self.assertEqual(dict(c), {'repaired': 1, 'excluded': 1})
        d = json.loads((rr.REPLAYS / 'b1.json').read_text(encoding='utf8'))
        self.assertEqual([(t['actor'], t['side']) for t in d['turns']], [('29412', 'first'), ('6', 'second')])
        self.assertEqual(d['turns'][1]['damage'], {'29412': 50})
        self.assertTrue((rr.EXCLUDED / 'b2.json').exists())
        self.assertIn('b2', rr.excluded_keys())
        self.assertEqual(dict(rr.repair_turns()), {})                                 # 다시 돌려도 할 일 없음

    def test_extract_remaps_actions_before_building(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('extract_t2', ROOT / 'tools/ml/extract.py')
        ex = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ex)
        rec = self.rec('x', ['29412', '2', '3', '4', '11'])
        rec['left'][0]['reread_from'] = '29413'
        rec['left'][4]['reread_from'] = '11'                                          # 같은 값은 무시
        self.assertEqual(ex.reread_map(rec), {'29413': '29412'})
        acts = [{'actor': '29413', 'damage': {'6': 1}}, {'actor': '6', 'damage': {'29413': 2}}]
        self.assertEqual(ex.remap_cids(acts, {'29412', '6'}, {'29413': '29412'}),
                         [{'actor': '29412', 'damage': {'6': 1}}, {'actor': '6', 'damage': {'29412': 2}}])
        self.assertIsNone(ex.remap_cids(acts, {'29412', '29413'}, {'29413': '29412'}))
        self.assertEqual(ex.remap_cids(acts, {'6'}, {'29413': '29412'}), acts)       # 밴 칸 등 전투에 없음 → 그대로
        src = (ROOT / 'tools/ml/extract.py').read_text(encoding='utf8')
        self.assertLess(src.index('acts = remap_cids(acts'), src.index('v2 = build_v2(rec, acts)'))

    def test_train_skips_inconsistent_turns(self):
        src = (ROOT / 'tools/ml/train.py').read_text(encoding='utf8')
        self.assertIn("if t['actor'] not in t['state']:", src)
        self.assertLess(src.index("if t['actor'] not in t['state']:"), src.index('X.append(skill_feats(t, ctx, aix))'))


class Wiring(unittest.TestCase):
    def test_cycle_rereads_before_extract_and_extract_skips(self):
        loop = (ROOT / 'tools/ml/loop.py').read_text(encoding='utf8')
        self.assertLess(loop.index("tools/ml/replay_reread.py'), '--apply'"), loop.index("tools/ml/extract.py'), '--delete'"))
        ex = (ROOT / 'tools/ml/extract.py').read_text(encoding='utf8')
        self.assertIn('from replay_reread import excluded_keys', ex)
        self.assertIn("if rec.get('key') in skip:", ex)


if __name__ == '__main__':
    unittest.main()
