"""Design 43 §7: Special League features prepared before the league opens (2026-12-14).

User: "미리필요한기능 만들어놔요  스페셜리그 별20개대전은 이미 기존에도 여러번 시행한적이있어요".
1. full S35 20-star statistics (every monster, collab twins) + same-team pair synergy in the pick score,
2. the 20-star rule on by date window or by the World Arena lobby showing the league (no restart at start/end),
3. read-only lobby watch, 4. portrait enrollment for newly favorited monsters.
Every write goes to a temporary folder; no runtime file is touched.
"""
import json
import shutil
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def ids():
    rows = json.loads((ROOT / 'data-reference/special-league/s35sl-lucksack.json').read_text(encoding='utf-8'))
    return {r['slug']: k for k, r in rows['monsters'].items()}


class Statistics(unittest.TestCase):
    def test_every_monster_and_the_old_top_75_unchanged(self):
        from rta_local import special_league as sl
        rows = sl.sl_stats()
        self.assertGreaterEqual(len(rows), 700)
        eshir = rows[ids()['eshir-2a']]
        self.assertEqual((eshir['rank'], eshir['picks'], eshir['win_rate']), (1, 86972, .526))
        self.assertTrue(all(r['stars'] in (1, 2, 3, 4, 5) for r in rows.values()))

    def test_collab_twins_share_statistics(self):
        from rta_local import special_league as sl
        self.assertEqual(sl.canonical('31112'), '30512')          # Tetsuya = Megumi Fushiguro
        self.assertIs(sl.stat_row('31112'), sl.stat_row('30512'))
        self.assertEqual(sl.canonical('14034'), '14034')

    def test_pairs(self):
        from rta_local import special_league as sl
        i = ids()
        row = sl.pair_row(i['sisroo-2a'], i['eshir-2a'])
        self.assertEqual(row['picks'], 16173)
        self.assertIs(sl.pair_row(i['eshir-2a'], i['sisroo-2a']), row)
        self.assertIsNone(sl.pair_row(i['eshir-2a'], '99999'))
        self.assertGreater(len(sl.sl_pairs()), 1500)


class Synergy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def test_synergy_term(self):
        from rta_local.special_league import SpecialLeaguePolicy
        i = ids()
        p = SpecialLeaguePolicy(self.planner)
        good = p.sl_synergy(i['eshir-2a'], [i['sisroo-2a']])
        self.assertGreater(good, 4)
        self.assertLess(good, 9)
        self.assertEqual(p.sl_synergy(i['eshir-2a'], []), 0.0)
        self.assertEqual(p.sl_synergy(i['eshir-2a'], [i['eshir-2a']]), 0.0)
        t = p.individual_terms(i['eshir-2a'], (i['sisroo-2a'],), 'account1', ())
        self.assertAlmostEqual(t['sl_synergy'], good)

    def test_inactive_policy_is_world_arena(self):
        from rta_local.policy import DraftPolicy
        from rta_local.special_league import SpecialLeaguePolicy
        i = ids()
        fav = [str(x) for x in json.loads((ROOT / 'profiles/world-arena-account1.json').read_text(encoding='utf-8'))['favorites']]
        pool = fav + [i['eshir-2a'], i['sisroo-2a']]
        sl = SpecialLeaguePolicy(self.planner)
        sl.active = False
        sl.sl_pool = pool
        wa = DraftPolicy(self.planner)
        own = fav[:3]
        rest = [x for x in pool if x not in own]
        self.assertEqual(sl.pick_order(rest, own, 'account1', (), 2), wa.pick_order(rest, own, 'account1', (), 2))
        self.assertNotIn('sl_prior', sl.individual_terms(fav[0], (), 'account1', ()))


class Activation(unittest.TestCase):
    def test_window(self):
        from rta_local.special_league import active
        sec = {'enabled': True, 'from': '2026-12-22 00:00', 'until': '2027-01-05 00:00'}
        self.assertFalse(active(sec, datetime(2026, 12, 21, 23, 59))[0])
        self.assertTrue(active(sec, datetime(2026, 12, 22, 0, 0))[0])
        self.assertTrue(active(sec, datetime(2027, 1, 4, 23, 0))[0])
        self.assertFalse(active(sec, datetime(2027, 1, 5, 0, 0))[0])
        self.assertTrue(active({'enabled': True}, datetime(2030, 1, 1))[0])
        self.assertTrue(active({'enabled': True, 'from': '2026-12-22'}, datetime(2026, 12, 22, 9))[0])
        self.assertFalse(active({'enabled': True, 'from': 'soon'}, datetime(2026, 12, 22))[0])
        self.assertFalse(active({}, datetime(2026, 12, 22))[0])
        self.assertFalse(active({'enabled': 'yes'}, datetime(2026, 12, 22))[0])

    def test_auto_from_the_lobby(self):
        from rta_local.special_league import active
        with tempfile.TemporaryDirectory() as d:
            seen = Path(d) / 'lobby-seen.json'
            now = datetime(2026, 12, 22, 12)
            self.assertFalse(active({'enabled': 'auto'}, now, seen)[0])
            seen.write_text(json.dumps({'seen_at': now.timestamp() - 3600}), encoding='utf-8')
            self.assertTrue(active({'enabled': 'auto'}, now, seen)[0])
            seen.write_text(json.dumps({'seen_at': now.timestamp() - 40 * 3600}), encoding='utf-8')
            self.assertFalse(active({'enabled': 'auto'}, now, seen)[0])

    def test_install(self):
        from rta_local.policy import LocalController
        from rta_local.special_league import SECTIONS, SpecialLeagueController, controller_class_for
        try:
            self.assertIs(controller_class_for({'special_league': {'enabled': 'auto'}}, 'tA'), SpecialLeagueController)
            self.assertIs(controller_class_for({'special_league': {'enabled': True, 'from': '2026-12-22',
                                                                   'until': '2099-01-01'}}, 'tB'), SpecialLeagueController)
            self.assertIs(controller_class_for({'special_league': {'enabled': True, 'until': '2000-01-01'}}, 'tC'),
                          LocalController)
            self.assertEqual(SECTIONS['tA'], {'enabled': 'auto'})
        finally:
            for k in ('tA', 'tB', 'tC'):
                SECTIONS.pop(k, None)

    def test_controller_follows_the_window(self):
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.special_league import SECTIONS, SpecialLeagueController
        planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        fav = json.loads((ROOT / 'profiles/world-arena-account1.json').read_text(encoding='utf-8'))['favorites']
        c = SpecialLeagueController('account1', fav, planner=planner)
        saved = SECTIONS.get('account1')
        try:
            SECTIONS['account1'] = {'enabled': True, 'until': '2000-01-01'}
            self.assertFalse(c.sl_active())
            SECTIONS['account1'] = {'enabled': True}
            self.assertFalse(c.sl_active())                 # cached for ACTIVE_RECHECK seconds
            c._sl_active = (time.monotonic() - 999, False, None)
            self.assertTrue(c.sl_active())
        finally:
            SECTIONS.pop('account1', None)
            if saved is not None:
                SECTIONS['account1'] = saved


class Button(unittest.TestCase):
    """Design 43 §8: the dashboard '스페셜 리그 시작' button (per account, no restart, between matches only)."""

    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        i = ids()
        cls.fav5 = [str(x) for x in json.loads((ROOT / 'profiles/world-arena-account1.json').read_text(encoding='utf-8'))['favorites']]
        cls.cheap = [i[s] for s in ('eshir-2a', 'sisroo-2a', 'roid-2a', 'lulu-and-friends-2a', 'seren-2a')]

    def setUp(self):
        from rta_local import special_league as sl
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (sl.MANUAL_FILE, dict(sl.SECTIONS))
        sl.MANUAL_FILE = Path(self.tmp.name) / 'manual.json'
        sl.SECTIONS.pop('account1', None)

    def tearDown(self):
        from rta_local import special_league as sl
        sl.MANUAL_FILE = self.saved[0]
        sl.SECTIONS.clear()
        sl.SECTIONS.update(self.saved[1])
        self.tmp.cleanup()

    def test_manual_flag(self):
        from rta_local import special_league as sl
        self.assertFalse(sl.manual_on('account1'))
        sl.set_manual('account1', True)
        self.assertTrue(sl.manual_on('account1'))
        self.assertFalse(sl.manual_on('account2'))
        self.assertEqual(sl.active({}, account='account1'), (True, '관리자 버튼'))
        self.assertFalse(sl.active({'enabled': False}, account='account1')[0])
        self.assertFalse(sl.active({}, account='account2')[0])
        sl.set_manual('account1', False)
        self.assertFalse(sl.active({}, account='account1')[0])

    def test_install_after_restart_follows_the_button(self):
        from rta_local import special_league as sl
        from rta_local.policy import LocalController
        self.assertIs(sl.controller_class_for({}, 'account1'), LocalController)
        sl.set_manual('account1', True)
        self.assertIs(sl.controller_class_for({}, 'account1'), sl.SpecialLeagueController)
        self.assertIs(sl.controller_class_for({}, 'account2'), LocalController)
        self.assertIs(sl.controller_class_for({'special_league': {'enabled': False}}, 'account1'), LocalController)

    def test_team_possible(self):
        from rta_local.special_league import team_possible
        self.assertEqual(team_possible(self.fav5), (False, 25))
        ok, fill = team_possible(self.fav5 + self.cheap)
        self.assertTrue(ok)
        self.assertLessEqual(fill, 20)

    def frame(self, match, own=()):
        avail = [x for x in self.fav5 + self.cheap if x not in own]
        return {'verified': True, 'account': 'account1', 'captured_at': 99.9, 'stage': 'pick', 'stage_id': 'pick:3',
                'match_id': match, 'own_turn': True, 'own': list(own), 'opponent': ['opponent:0'],
                'monster_ids': {'opponent:0': '13812'}, 'tentative': [], 'available': avail,
                'pick_count': 2, 'confirm_enabled': False, 'pool_verified': True, 'pool_page_key': 'p0',
                'pool_gestures': {}}

    def test_switch_in_place_between_matches(self):
        from rta_local import special_league as sl
        from rta_local.policy import LocalController
        c = LocalController('account1', self.fav5 + self.cheap, planner=self.planner)
        c.pick_hold_path = ROOT / 'tests' / 'no-such-profile.json'
        c.prepare_policy()
        c.budget.reserve('m1', 30)
        c.budget.data['pending'] = {'id': 'm1'}             # a match is in progress when the button is pressed
        same = sl.switch_controller(c, True, section={})
        self.assertIs(same, c)
        self.assertIsInstance(c, sl.SpecialLeagueController)
        self.assertIsInstance(c.draft_policy, sl.SpecialLeaguePolicy)
        own = self.fav5[:3]
        action = c.plan(self.frame('m1', own), 100.0)          # the running draft keeps World Arena rules
        self.assertEqual(action.kind, 'pick')
        self.assertFalse(c.draft_policy.active)
        self.assertFalse(c.match_mode(self.frame('m1')))
        self.assertTrue(c.match_mode(self.frame('m2')))       # the next match is 20-star
        sl.switch_controller(c, False, section={})
        self.assertTrue(c.match_mode(self.frame('m2')))       # still m2: unchanged midway
        self.assertFalse(c.match_mode(self.frame('m3')))      # off from the next match


class Dashboard(unittest.TestCase):
    def setUp(self):
        from rta_local import special_league as sl
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (sl.MANUAL_FILE, dict(sl.SECTIONS))
        sl.MANUAL_FILE = Path(self.tmp.name) / 'manual.json'

    def tearDown(self):
        from rta_local import special_league as sl
        sl.MANUAL_FILE = self.saved[0]
        sl.SECTIONS.clear()
        sl.SECTIONS.update(self.saved[1])
        self.tmp.cleanup()

    def call(self, favorites, on=True, cfg=None):
        import threading
        from types import SimpleNamespace
        from swmanager.dashboard import Dashboard as D
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import LocalController
        planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        c = LocalController('account1', favorites, planner=planner)
        c.prepare_policy()
        started = []
        worker = SimpleNamespace(id='account1', world_cycle=SimpleNamespace(runtime=SimpleNamespace(controller=c)),
                                 control=threading.RLock(), history=[])
        ui = SimpleNamespace(manager=SimpleNamespace(cfg=cfg or {}), account_name=lambda w: '다에',
                             start_world_arena_batch=lambda w: started.append(w))
        try:
            text = D.special_league_switch(ui, worker, on)
        except ValueError as exc:
            text = 'ERR ' + str(exc)
        return text, c, started

    def test_refuses_all_five_star_favorites(self):
        from rta_local import special_league as sl
        fav = [str(x) for x in json.loads((ROOT / 'profiles/world-arena-account1.json').read_text(encoding='utf-8'))['favorites']]
        text, c, started = self.call(fav)
        self.assertTrue(text.startswith('ERR 다에: 즐겨찾기'), text)
        self.assertFalse(started)
        self.assertFalse(sl.manual_on('account1'))
        self.assertNotIsInstance(c, sl.SpecialLeagueController)

    def test_starts_the_batch(self):
        from rta_local import special_league as sl
        i = ids()
        fav = [str(x) for x in json.loads((ROOT / 'profiles/world-arena-account1.json').read_text(encoding='utf-8'))['favorites']]
        fav += [i[s] for s in ('eshir-2a', 'sisroo-2a', 'roid-2a')]
        text, c, started = self.call(fav)
        self.assertIn('스페셜 리그(20성) 켬', text)
        self.assertEqual(len(started), 1)
        self.assertTrue(sl.manual_on('account1'))
        self.assertIsInstance(c, sl.SpecialLeagueController)
        text, c2, started = self.call(fav, cfg={'special_league': {'enabled': False}})
        self.assertTrue(text.startswith('ERR'), text)


class LobbyWatch(unittest.TestCase):
    def stub(self, texts, folder):
        from swmanager.world_arena_live import WorldVision

        class Stub:
            SL_BOXES = WorldVision.SL_BOXES
            SL_WORDS = WorldVision.SL_WORDS
            SL_EVERY = WorldVision.SL_EVERY
            SL_TRIES = 3
            watch_special_league = WorldVision.watch_special_league
            root = ROOT / 'no-such-root' / 'templates' / 'world_arena'

            def caption(self, im, box):
                return texts[WorldVision.SL_BOXES.index(box)]
        s = Stub()
        s.sl_dir = folder
        return s

    def image(self):
        from PIL import Image
        return Image.new('RGB', (1000, 562))

    def test_seen(self):
        with tempfile.TemporaryDirectory() as d:
            s = self.stub(['스페셜리그', '스페셜리그종료50일남음'], d)
            self.assertTrue(s.watch_special_league(self.image()))
            seen = json.loads((Path(d) / 'lobby-seen.json').read_text(encoding='utf-8'))
            self.assertLess(time.time() - seen['seen_at'], 60)
            self.assertEqual(len(list(Path(d).glob('lobby-2*.png'))), 1)
            self.assertIsNone(s.watch_special_league(self.image()))       # next look in SL_EVERY s

    def test_normal_season(self):
        with tempfile.TemporaryDirectory() as d:
            s = self.stub(['랭킹전', '월드아레나시즌종료'], d)
            self.assertFalse(s.watch_special_league(self.image()))
            self.assertFalse((Path(d) / 'lobby-seen.json').exists())
            self.assertEqual(len((Path(d) / 'lobby-watch.jsonl').read_text(encoding='utf-8').splitlines()), 1)

    def test_waits_for_ocr(self):
        with tempfile.TemporaryDirectory() as d:
            s = self.stub(['', ''], d)
            self.assertIsNone(s.watch_special_league(self.image()))
            self.assertIsNone(s.watch_special_league(self.image()))
            self.assertFalse(s.watch_special_league(self.image()))       # gives up after SL_TRIES, records it


class Enrollment(unittest.TestCase):
    def test_enroll_named_ids_only(self):
        import sys
        sys.path.insert(0, str(ROOT / 'tools'))
        import enroll_roster_portraits as tool
        frame = str(ROOT / 'qa-native/world-arena-20261030/pick-first.png')
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(ROOT / 'profiles/world-arena-account1.json', Path(d) / 'world-arena-account1.json')
            before = (Path(d) / 'world-arena-account1.json').read_bytes()
            with self.assertRaises(SystemExit):
                tool.main(['account1', frame, '--apply', '--profiles', d, '--rosters', d])
            new = tool.main(['account1', frame, '--ids', '16312,28915', '--profiles', d, '--rosters', d])
            self.assertEqual(sorted(new), ['16312', '28915'])
            self.assertEqual((Path(d) / 'world-arena-account1.json').read_bytes(), before)   # dry run
            tool.main(['account1', frame, '--ids', '16312', '--apply', '--profiles', d, '--rosters', d])
            raw = (Path(d) / 'world-arena-account1.json').read_bytes()
            self.assertEqual(raw.count(b'\r\n'), raw.count(b'\n'))                           # CRLF kept
            prof = json.loads(raw.decode('utf-8'))
            self.assertIn('16312', prof['favorites'])
            self.assertTrue(Path(prof['portraits']['16312']).exists())
            self.assertNotIn('28915', prof['favorites'])
            from PIL import Image
            with Image.open(prof['portraits']['16312']) as im:
                self.assertEqual(im.size, (73, 73))


if __name__ == '__main__':
    unittest.main()
