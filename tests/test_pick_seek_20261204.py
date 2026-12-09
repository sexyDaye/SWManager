"""docs/okjeol/pick-plan-20261204.md 0·1단계: logged pick score = ranked score; off-page first choice is sought early."""
import json
import random
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        # 옥절 favorites when these tests were written (12-04 11:xx). Fixed so the 16:4x favorites change (39, some
        # on pick_hold) does not turn the early-seek scenarios into skips.
        cls.fav = ['13812', '31112', '16812', '15712', '26312', '28112', '16813', '25313', '25013', '26113', '21513',
                   '28613', '16613', '35913', '16611', '22211', '16811', '25011', '23711', '13811', '16615', '23115',
                   '21811', '28915', '18611', '20714', '28615', '14512', '30614', '19712', '22611', '16111', '26313',
                   '31311', '30012', '15713', '16115']

    def policy(self):
        from rta_local.policy import DraftPolicy
        return DraftPolicy(self.planner)


class LoggedScoreIsRankedScore(Base):
    def test_explain_individual_equals_ranking_individual(self):
        p = self.policy()
        rng = random.Random(4)
        opp_pool = ['15713', '13812', '25313', '23711', '16613', '35913', '18611', '21811', '31112', '28613']
        for _ in range(12):
            own = rng.sample(self.fav, rng.randint(0, 4))
            opp = rng.sample(opp_pool, rng.randint(0, 5))
            cands = [i for i in self.fav if i not in own][:8]
            for row in p.explain(cands, own, 'account2', opp):
                self.assertAlmostEqual(row['individual'], round(p.individual(row['id'], tuple(own), 'account2', tuple(opp)), 2),
                                       places=2)

    def test_own_record_logged_with_the_account2_weight(self):
        p = self.policy()
        stats = p.stats_for('account2')
        row = p.explain(['28915'], [], 'account2', ['15713'])[0]
        self.assertAlmostEqual(row['own_record'], round(450 * stats.own_delta('account2', '28915'), 2), places=2)


class EarlySeek(Base):
    OPP = {'opponent:0': '13812'}   # 불바네사 visible: top 갑수 56.5, 주노 64.5 2nd (12-04 data)

    def controller(self):
        from rta_local.policy import LocalController
        c = LocalController('account2', self.fav, planner=self.planner)
        c.pick_hold_path = ROOT / 'no-such-profile.json'   # live pick_hold is not part of these scenarios
        c.budget.reserve('m1', 30)
        return c

    def frame(self, available, gestures=True, stage_id='pick:1:2', pick_count=2, at=99.9):
        return {'verified': True, 'account': 'account2', 'captured_at': at, 'stage': 'pick', 'stage_id': stage_id,
                'match_id': 'm1', 'own_turn': True, 'own': [], 'opponent': list(self.OPP),
                'monster_ids': dict(self.OPP), 'tentative': [], 'available': list(available),
                'pick_count': pick_count, 'confirm_enabled': False, 'pool_verified': True, 'pool_page_key': 'p0',
                'pool_gestures': ({'right': [[600, 970], [200, 970]], 'left': [[200, 970], [600, 970]]}
                                  if gestures else {})}

    def desired(self):
        cands = [i for i in self.fav if i not in self.OPP.values()]
        return self.policy().pick_order(cands, [], 'account2', tuple(self.OPP.values()), picks_left=2)

    def close_second(self):
        """Top choice off-page; the best visible one is in the logged top six and within the old 10-point rule."""
        d = self.desired()
        rows = {r['id']: r['individual'] for r in
                self.policy().explain(d[:6], [], 'account2', tuple(self.OPP.values()))}
        for k in range(1, 6):
            if rows[d[0]] - rows[d[k]] < 10:
                return d[0], list(d[k:k + 8])
        self.skipTest('no candidate within 10 points of the top choice')

    def test_off_page_first_choice_is_sought_early(self):
        top, visible = self.close_second()
        c = self.controller()
        action = c.plan(self.frame(visible), 100.0)
        self.assertEqual((action.kind, action.value), ('scroll_pool', 'right'))
        self.assertIn(':pool:%s:right:' % top, action.token)
        self.assertEqual(c._draft_pick_intent.get('seek_reason'), 'early')

    def test_late_in_the_turn_the_old_rule_applies(self):
        top, visible = self.close_second()
        c = self.controller()
        c.data['draft_round_since'] = {'key': 'm1|pick:1:2', 'since': 80.0}   # turn started 20 s ago
        action = c.plan(self.frame(visible), 100.0)
        rows = {r['id']: r['individual'] for r in c._draft_pick_intent['explain']}
        if rows.get(top, 0) - rows.get(visible[0], 0) >= 10:
            self.skipTest('fixture gap is over the far_better rule')
        self.assertEqual(action.kind, 'pick')
        self.assertIn(action.value, visible)

    def test_not_found_on_either_page_is_not_sought_again_this_match(self):
        top, visible = self.close_second()
        c = self.controller()
        c.data['draft_pool_missing'] = {'match': 'm1', 'ids': [top]}
        action = c.plan(self.frame(visible), 100.0)
        self.assertEqual(action.kind, 'pick')
        self.assertIn(action.value, visible)

    def test_both_directions_used_records_missing(self):
        top, visible = self.close_second()
        c = self.controller()
        frame = self.frame(visible)
        c._draft_pool_scope = ('m1', 'pick:1:2')
        c._draft_pool_searches = {top: {'key': ('m1', 'pick:1:2', top), 'used': {'right', 'left'},
                                        'token': None, 'direction': None}}
        c._draft_pool_moves = 2
        self.assertIsNone(c.seek_draft_candidate(frame, top))
        self.assertIn(top, c.data['draft_pool_missing']['ids'])

    def test_best_visible_outside_the_top_six_counts_as_far_better(self):
        d = self.desired()
        visible = d[7:12]          # nothing from the logged top six is on screen
        c = self.controller()
        c.data['draft_round_since'] = {'key': 'm1|pick:1:2', 'since': 50.0}   # late: only the old rules can seek
        action = c.plan(self.frame(visible), 100.0)
        self.assertEqual(action.kind, 'scroll_pool')
        self.assertEqual(c._draft_pick_intent.get('seek_reason'), 'far_better')

    def test_pick_record_carries_visibility(self):
        top, visible = self.close_second()
        c = self.controller()
        c.plan(self.frame([top] + visible), 100.0)
        self.assertTrue(c._draft_pick_intent['wanted_visible'])
        self.assertIsNone(c._draft_pick_intent['seek_reason'])
        self.assertIn(top, c._draft_pick_intent['visible'])


class SettleAfterSwipe(EarlySeek):
    """12-05 09:15 옥절 bda2678b: after the right swipe the first page frame had 10 of 22 tiles unread, the bot scrolled
    back at once and logged 'not found on either page' for 벨라쥬엘 17012 (the saved page reads it offline)."""
    test_off_page_first_choice_is_sought_early = None
    test_late_in_the_turn_the_old_rule_applies = None
    test_not_found_on_either_page_is_not_sought_again_this_match = None
    test_both_directions_used_records_missing = None
    test_best_visible_outside_the_top_six_counts_as_far_better = None
    test_pick_record_carries_visibility = None

    def page(self, visible, unknown, now):
        f = self.frame(visible, at=now - .1)
        f['pool_page_ids'] = list(visible) + [None] * unknown
        f['pool_page_key'] = 'p1'
        return f

    def swiped(self):
        top, visible = self.close_second()
        c = self.controller()
        first = c.plan(self.frame(visible), 100.0)
        self.assertEqual(first.kind, 'scroll_pool')
        # the runtime ACKs the swipe once the page key changed (world_arena_runtime pool_scroll_observation)
        c.acknowledge(first.token, True)
        c.data['pool_navigation_observation'] = {'account': 'account2', 'match_id': 'm1', 'stage_id': 'pick:1:2',
                                                 'token': first.token, 'direction': 'right', 'changed': True}
        return top, visible, c

    def test_mostly_unread_page_is_re_read_before_it_counts(self):
        top, visible, c = self.swiped()
        self.assertIsNone(c.plan(self.page(visible[2:], 10, 100.6), 100.6))      # 0.6 s after the swipe, 10 unread: wait

    def test_readable_page_without_the_target_moves_on(self):
        top, visible, c = self.swiped()
        action = c.plan(self.page(visible[2:], 1, 100.6), 100.6)
        self.assertIsNotNone(action)

    def test_wait_is_bounded(self):
        top, visible, c = self.swiped()
        self.assertIsNotNone(c.plan(self.page(visible[2:], 10, 101.8), 101.8))   # past POOL_SETTLE_WAIT: decide anyway

    def test_target_read_on_the_settled_page_is_picked(self):
        top, visible, c = self.swiped()
        action = c.plan(self.page([top] + visible[2:], 1, 100.9), 100.9)
        self.assertEqual((action.kind, action.value), ('pick', top))


if __name__ == '__main__':
    unittest.main()
