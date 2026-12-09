"""2026-11-26 account2 7th match: a draft scroll_pool left pending blocked the whole battle and the restart."""
import unittest

from swmanager.world_arena import Action, Controller
from swmanager.world_arena_runtime import LocalRunner


class StaleScroll(unittest.TestCase):
    old = ('m7', 'pick', '4:5')

    def test_same_page_still_needs_observation(self):
        frame = {'match_id': 'm7', 'stage': 'pick', 'stage_id': '4:5', 'verified': True}
        self.assertFalse(LocalRunner.accepted(Action('scroll_pool', 'right', 't'), frame, self.old))

    def test_battle_frame_settles_scroll(self):
        frame = {'match_id': 'm7', 'stage': 'turn', 'stage_id': '1', 'verified': True}
        self.assertTrue(LocalRunner.accepted(Action('scroll_pool', 'right', 't'), frame, self.old))

    def test_result_frame_settles_scroll(self):
        frame = {'match_id': None, 'stage': 'result', 'stage_id': None, 'verified': True}
        self.assertTrue(LocalRunner.accepted(Action('scroll_pool', 'right', 't'), frame, self.old))

    def test_unverified_frame_does_not(self):
        frame = {'match_id': 'm7', 'stage': 'turn', 'stage_id': '1', 'verified': False}
        self.assertFalse(LocalRunner.accepted(Action('scroll_pool', 'right', 't'), frame, self.old))

    def test_scroll_settled_by_stage_change_does_not_crash(self):
        # 2026-11-27 20:20 account2: the core (Nicki) pool seek was pending when the draft moved to
        # opponent_pick; settling it built the page observation from None -> TypeError, worker stopped.
        c = Controller('account2', list('abcdefghij'))
        r = LocalRunner(c, lambda *args: True, lambda *args: None, lambda data: True)
        r.pending = (Action('scroll_pool', 'right', 'm7:4:5:pool:16115:right:k'), 1.0, self.old)
        r.pending_scroll_proof = {'frame': None, 'sent_at': 1.0}
        frame = {'account': 'account2', 'match_id': 'm7', 'stage': 'opponent_pick', 'stage_id': '5:5',
                 'verified': True, 'captured_at': 2.0, 'own_turn': False}
        r.step(frame, 2.0)
        self.assertIsNone(r.pending)
        self.assertNotIn('pool_navigation_observation', c.data)


class UnacknowledgedScroll(unittest.TestCase):
    """2026-12-04 00:09 account2: an opener pool scroll never acknowledged held the pick turn 35 s (game auto-pick)."""

    def test_scroll_settles_after_timeout_and_the_pick_follows(self):
        import json
        from pathlib import Path
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import LocalController
        root = Path(__file__).resolve().parents[1]
        planner = SkillPlanner.load(root / 'data-reference/swarfarm/catalog.json')
        fav = json.loads((root / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']
        top = '15713'
        page = [None] + [i for i in fav if i != top][:21]
        f0 = {'account': 'account2', 'match_id': 'm9', 'stage': 'pick', 'stage_id': 'pick:0:0', 'verified': True,
              'own_turn': True, 'own': [], 'opponent': [], 'monster_ids': {}, 'tentative': [],
              'available': [i for i in page if i], 'available_ordered': True, 'pick_count': 1,
              'confirm_enabled': False, 'pool_verified': True, 'pool_page_key': 'k0', 'pool_page_ids': page,
              'pool_gestures': {'right': {'start': [1600, 900], 'end': [500, 900], 'duration_ms': 180},
                                'left': {'start': [500, 900], 'end': [1600, 900], 'duration_ms': 180}}}
        drifting = dict(f0, pool_page_key='k-drift')      # no proof match: neither unchanged nor 2+ tiles moved
        c = LocalController('account2', fav, planner=planner)
        c.budget.reserve('m9', 30)
        r = LocalRunner(c, lambda *a: True, lambda *a: None, lambda d: True)
        t = 100.0
        kinds = []
        for i, f in enumerate([f0] + [drifting] * 10):
            t += 0 if i == 0 else .5
            a = r.step(dict(f, captured_at=t - .05), t)
            kinds.append(a and (a.kind, a.value))
        self.assertEqual(kinds[0], ('scroll_pool', 'right'))
        self.assertIsNone(kinds[3])                       # still waiting inside the settle window
        picks = [k for k in kinds if k and k[0] == 'pick']
        self.assertTrue(picks, kinds)                      # the turn is not lost
        self.assertLessEqual(kinds.index(picks[0]), 8)     # within ~4 s of the first scroll

    def test_unverified_pool_after_scroll_still_settles(self):
        # 00:17: the page after a right scroll read 25013 twice -> pool_verified False; the 2nd pick was lost.
        import json
        from pathlib import Path
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import LocalController
        root = Path(__file__).resolve().parents[1]
        ev = root / 'data-runtime/world-arena-evidence/925c8cad406448c181d3168dfa179450'
        if not (ev / '0012.json').exists():
            self.skipTest('evidence not on disk')
        planner = SkillPlanner.load(root / 'data-reference/swarfarm/catalog.json')
        fav = json.loads((root / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']
        before = json.loads((ev / '0012.json').read_text(encoding='utf8'))['frame']
        after = json.loads((ev / 'stall-1796311064637274100.json').read_text(encoding='utf8'))
        after = after.get('frame', after)
        self.assertFalse(after['pool_verified'])
        c = LocalController('account2', fav, planner=planner)
        c.budget.reserve(before['match_id'], 30)
        r = LocalRunner(c, lambda *a: True, lambda *a: None, lambda d: True)
        r.pending = (Action('scroll_pool', 'right', before['match_id'] + ':pick:2:3:pool:x:right:k'), 100.0,
                     ('%s' % before['match_id'], 'pick', 'pick:2:3'))
        r.stage = r.pending[2]
        r.pending_scroll_proof = {'frame': LocalRunner.pool_scroll_proof(dict(before, captured_at=99.9)), 'sent_at': 100.0}
        out = [r.step(dict(after, captured_at=t - .05), t) for t in (101.0, 102.0, 102.6, 103.1)]
        self.assertIsNone(out[0])
        picks = [a for a in out if a is not None and a.kind == 'pick']
        self.assertTrue(picks, out)
        self.assertIn(picks[0].value, after['available'])


if __name__ == '__main__':
    unittest.main()
