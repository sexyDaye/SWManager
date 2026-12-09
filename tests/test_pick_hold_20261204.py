"""docs/okjeol/pick-plan-20261204.md 즐겨찾기 교체: profile `pick_hold` favorites are recognised but never picked."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPP = {'opponent:0': '13812'}


class PickHold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.fav = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']

    def setUp(self):
        fd, name = tempfile.mkstemp(suffix='.json')
        os.close(fd)
        self.path = Path(name)
        self.addCleanup(self.path.unlink)

    def write(self, hold):
        self.path.write_text(json.dumps({'favorites': self.fav, 'pick_hold': hold}), encoding='utf8')
        t = time.time() + len(hold)  # distinct mtime per write
        os.utime(self.path, (t, t))

    def controller(self, account='account2'):
        from rta_local.policy import LocalController
        c = LocalController(account, self.fav, planner=self.planner)
        c.pick_hold_path = self.path
        c.budget.reserve('m1', 30)
        return c

    def frame(self, available, account='account2'):
        return {'verified': True, 'account': account, 'captured_at': 99.9, 'stage': 'pick', 'stage_id': 'pick:1:2',
                'match_id': 'm1', 'own_turn': True, 'own': [], 'opponent': list(OPP), 'monster_ids': dict(OPP),
                'tentative': [], 'available': list(available), 'pick_count': 2, 'confirm_enabled': False,
                'pool_verified': True, 'pool_page_key': 'p0', 'pool_gestures': {}}

    def desired(self):
        from rta_local.policy import DraftPolicy
        cands = [i for i in self.fav if i not in OPP.values()]
        return DraftPolicy(self.planner).pick_order(cands, [], 'account2', tuple(OPP.values()), picks_left=2)

    def test_top_choice_on_hold_is_not_picked(self):
        d = self.desired()
        top, visible = d[0], d[:10]
        self.write({})
        free = self.controller().plan(self.frame(visible), 100.0)
        self.assertEqual((free.kind, free.value), ('pick', top))
        self.write({top: 'runes pending'})
        c = self.controller()
        action = c.plan(self.frame(visible), 100.0)
        self.assertEqual(action.kind, 'pick')
        self.assertNotEqual(action.value, top)
        self.assertIn(top, c._draft_pick_intent['held'])
        self.assertNotIn(top, c._draft_pick_intent['preferred'])

    def test_held_monster_is_not_sought_off_page(self):
        d = self.desired()
        self.write({d[0]: 'runes pending'})
        c = self.controller()
        action = c.plan(self.frame(d[3:12]), 100.0)
        self.assertNotEqual(action.kind, 'scroll_pool')
        self.assertNotEqual(action.value, d[0])

    def test_release_is_read_without_restart(self):
        d = self.desired()
        self.write({d[0]: 'runes pending'})
        c = self.controller()
        self.assertEqual(c.pick_hold(), frozenset({d[0]}))
        self.write({})
        self.assertEqual(c.pick_hold(), frozenset())

    def test_missing_or_broken_profile_keeps_last_value(self):
        self.write({'17012': 'x'})
        c = self.controller()
        self.assertEqual(c.pick_hold(), frozenset({'17012'}))
        self.path.write_text('{broken', encoding='utf8')
        os.utime(self.path, (time.time() + 50, time.time() + 50))
        self.assertEqual(c.pick_hold(), frozenset({'17012'}))

    def test_other_accounts_without_hold_unchanged(self):
        from rta_local.policy import LocalController
        c = LocalController('account1', self.fav, planner=self.planner)
        c.pick_hold_path = ROOT / 'no-such-profile.json'
        self.assertEqual(c.pick_hold(), frozenset())

    def test_live_profiles_hold_only_favorites(self):
        for p in sorted((ROOT / 'profiles').glob('rta-local-account*.json')):
            prof = json.loads(p.read_text(encoding='utf8'))
            hold = prof.get('pick_hold') or {}
            self.assertTrue(set(hold) <= set(map(str, prof['favorites'])), p.name)


class HeldPortraitsNamePoolTilesOnly(unittest.TestCase):
    """19:4x: 카자마 진 33112 / 벨라쥬엘 17012 portraits cut 테츠야 31112 / 벨제뷔트 23115 team-panel margins under the
    tall rule (qa-native/pick-plan-20261204/fav_regress.json). Held favorites are left out of team/opponent rows."""
    FIX = ROOT / 'evidence/pick-hold-20261204'

    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.vision import Recognizer
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        cls.rec = Recognizer(ROOT / 'profiles/account2.json')

    def adapter(self, hold):
        from swmanager.world_arena import Controller
        from swmanager.world_arena_adapter import WorldScreenAdapter
        from swmanager.world_arena_live import WorldVision
        c = Controller('account2', self.profile['favorites'], planner=self.planner)
        if hold is not None:
            c.pick_hold = lambda: frozenset(hold)
        a = WorldScreenAdapter('account2', c, WorldVision(ROOT / 'profiles', self.rec.energy_bank), self.profile, ROOT)
        a._layout_probe = True
        return a

    def own(self, a, name, index):
        from PIL import Image
        from swmanager import world_arena_adapter as A
        from swmanager.world_arena_screen import normalized
        im = normalized(Image.open(self.FIX / name).convert('RGB'))
        return {r['index']: r['monster_id'] for r in a.roster(im, A.OWN)}.get(index)

    def test_no_hold_reads_with_every_portrait(self):
        self.assertIsNone(self.adapter(None).roster_portraits())
        self.assertIsNone(self.adapter(set()).roster_portraits())

    def test_held_portraits_are_left_out_of_rows(self):
        a = self.adapter({'33112', '17012', '99999'})
        cands = a.roster_portraits()
        self.assertNotIn('33112', cands)
        self.assertNotIn('17012', cands)
        self.assertEqual(cands, frozenset(a.portraits) - {'33112', '17012'})

    def test_team_rows_read_as_before_the_additions(self):
        hold = {'17012', '28311', '29111', '21113', '33112'}
        self.assertEqual(self.own(self.adapter(hold), 'tetsuya-own4.jpg', 4), '31112')
        self.assertEqual(self.own(self.adapter(hold), 'beelzebub-own3.jpg', 3), '23115')
        # 23:0x own-row colour-aware margin: the rows read without the hold too (release no longer needs the hold)
        self.assertEqual(self.own(self.adapter(None), 'tetsuya-own4.jpg', 4), '31112')
        self.assertEqual(self.own(self.adapter(None), 'beelzebub-own3.jpg', 3), '23115')

    def test_opponent_rows_keep_the_strict_margin(self):
        from PIL import Image
        from swmanager import world_arena_adapter as A
        from swmanager.world_arena_screen import normalized
        a = self.adapter(None)
        im = normalized(Image.open(self.FIX / 'tetsuya-own4.jpg').convert('RGB'))
        x1, y1, x2, y2 = A.OWN[4]
        self.assertIsNone(a.identity(im[y1:y2, x1:x2], None, tall=True)[0])   # same crop, not an own row


if __name__ == '__main__':
    unittest.main()
