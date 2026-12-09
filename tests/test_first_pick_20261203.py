"""Design 34 §7.16 (user 2026-12-03 23:3x "선픽이나 상대방의 픽에 대해서 대응할 만한 카드 … 옥절 계정에 반영해서 픽").

The opener table counts only the first picker's pick 1 (the second picker's first pick is a reply), comes from the
collected replays and is rebuilt every learning cycle with the reply table.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'ml'))
import response_pick  # noqa: E402


def match(key, first, second, first_won):
    # pick numbers: first picker 1,4,5,8,9 / second picker 2,3,6,7,10
    return {'key': key, 'at': key, 'first_won': first_won,
            'first': [{'pick_no': n, 'cid': c} for n, c in zip((1, 4, 5, 8, 9), first)],
            'second': [{'pick_no': n, 'cid': c} for n, c in zip((2, 3, 6, 7, 10), second)]}


class FirstPickTable(unittest.TestCase):
    def test_only_the_first_pickers_pick_one_counts(self):
        ms = [match('a', 'ABCDE', 'FGHIJ', True), match('b', 'AKLMN', 'FOPQR', False),
              match('c', 'SBCDE', 'AGHIJ', True)]
        games, rows = response_pick.first_pick_rows(ms)
        self.assertEqual(games, 3)
        self.assertEqual(rows['A'], [2, 1, 3])      # opened twice (won 1), seen 3 times (once as a reply)
        self.assertEqual(rows['S'], [1, 1, 1])
        self.assertEqual(rows['F'][:2], [0, 0])     # the second picker's first pick is a reply, never an opener
        self.assertEqual(rows['B'][:2], [0, 0])

    def test_thin_load_keeps_the_live_table(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'data-reference').mkdir()
            target = Path(d) / 'data-reference' / 'replay-first-pick.json'
            target.write_text('{"first_pick": {"X": [9, 9, 9]}}', encoding='utf8')
            with mock.patch.object(response_pick, 'ROOT', Path(d)):
                response_pick.write_first_pick([match('a', 'ABCDE', 'FGHIJ', True)])
                self.assertIn('"X"', target.read_text(encoding='utf8'))
                ms = [match(str(i), 'ABCDE', 'FGHIJ', i % 2 == 0) for i in range(600)]
                response_pick.write_first_pick(ms)
            data = json.loads(target.read_text(encoding='utf8'))
            self.assertEqual(data['matches'], 600)
            self.assertEqual(data['first_pick']['A'], [600, 300, 600])
            self.assertNotIn('X', data['first_pick'])

    def test_cycle_and_write_rebuild_the_opener_table(self):
        src = (ROOT / 'tools/ml/response_pick.py').read_text(encoding='utf8')
        cycle = src.split("if '--cycle' in sys.argv:")[1].split('return')[0]
        self.assertIn('write_first_pick(ms)', cycle)

    def test_live_table_has_no_reply_only_openers(self):
        data = json.loads((ROOT / 'data-reference/replay-first-pick.json').read_text(encoding='utf8'))
        self.assertIn('선픽 쪽 1픽만', data['source'])
        self.assertGreaterEqual(data['matches'], 500)
        # 물차우 16611: 52 'first picks' in the old both-sides table, a reply pick in practice
        self.assertLess(data['first_pick'].get('16611', [0])[0], 5)

    def test_engine_openers_come_from_the_new_table(self):
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import DraftPolicy
        policy = DraftPolicy(SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json'))
        for account in ('account1', 'account2'):
            fav = json.loads((ROOT / f'profiles/rta-local-{account}.json').read_text(encoding='utf8'))['favorites']
            opener = policy.pick_order(fav, [], account)[0]
            self.assertGreaterEqual(policy.replay_first_pick(opener)[0], 20, (account, opener))
        # account3 has no favorites profile: it uses the same pick_order with its live roster



class OffPageOpener(unittest.TestCase):
    """§7.16 F6 (user 2026-12-04 00:0x "오른쪽으로 스크롤해서 꺼낼 수도 있는 점"): the opener off-page is sought."""

    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.fav = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']

    def controller(self):
        from rta_local.policy import LocalController
        c = LocalController('account2', self.fav, planner=self.planner)
        c.budget.reserve('m1', 30)
        return c

    def frame(self, available, own=(), opponents=None, pick_count=1, stage_id='pick:1:1'):
        return {'verified': True, 'account': 'account2', 'captured_at': 1.0, 'stage': 'pick', 'stage_id': stage_id,
                'match_id': 'm1', 'own_turn': True, 'own': list(own), 'opponent': list(opponents or {}),
                'monster_ids': dict(opponents or {}), 'tentative': [], 'available': list(available),
                'pick_count': pick_count, 'confirm_enabled': False, 'pool_verified': True, 'pool_page_key': 'p0',
                'pool_gestures': {'right': [[600, 970], [200, 970]], 'left': [[200, 970], [600, 970]]}}

    def wanted_opener(self):
        from rta_local.policy import DraftPolicy
        return DraftPolicy(self.planner).pick_order(self.fav, [], 'account2')[0]

    def test_off_page_opener_is_sought_by_scrolling(self):
        top = self.wanted_opener()
        visible = [i for i in self.fav if i != top][:8]
        action = self.controller().plan(self.frame(visible), 1.1)
        self.assertEqual((action.kind, action.value), ('scroll_pool', 'right'))
        self.assertIn(':pool:%s:right:' % top, action.token)

    def test_visible_opener_is_picked_without_scrolling(self):
        top = self.wanted_opener()
        visible = [top] + [i for i in self.fav if i != top][:7]
        action = self.controller().plan(self.frame(visible), 1.1)
        self.assertEqual((action.kind, action.value), ('pick', top))

    def test_no_scroll_left_falls_back_to_the_best_visible(self):
        # seek_draft_candidate gives up (no gesture left / 4 moves used) -> the best visible favorite, as before
        top = self.wanted_opener()
        visible = [i for i in self.fav if i != top][:8]
        frame = self.frame(visible)
        frame['pool_gestures'] = {}
        action = self.controller().plan(frame, 1.1)
        self.assertEqual(action.kind, 'pick')
        self.assertIn(action.value, visible)

    def test_later_picks_keep_the_far_better_rule(self):
        # with an opponent pick visible the opener rule does not apply (unchanged 10-point rule)
        src = (ROOT / 'rta_local/policy.py').read_text(encoding='utf8')
        self.assertIn('opener=not own and not opponents and remaining>0', src)


if __name__ == '__main__':
    unittest.main()
