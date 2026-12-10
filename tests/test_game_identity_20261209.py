"""Design 36 (2026-12-09): another game account (훈익) on slot 3 keeps its own state; 희옥's stays untouched."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from swmanager import game_identity
from swmanager.store import Store
from swmanager.world_arena import MatchJournal


def config(data_dir, chosen=None):
    if chosen is not None:
        (Path(data_dir) / 'game-identity.json').write_text(json.dumps(chosen), encoding='utf-8')
    return {'data_dir': str(data_dir), 'accounts': [
        {'id': 'account2', 'summoner_name': '옥절', 'world_arena_profile': 'p2.json'},
        {'id': 'account3', 'summoner_name': '희옥', 'world_arena_profile': 'p3.json',
         'exploration': {'target': 'chaos5'},
         'identities': {'hunik': {'summoner_name': '훈익', 'dimension_auto_region': 'karzhan',
                                  'initial_flags': {'dungeon': 'giant'}}}}]}


class IdentityConfig(unittest.TestCase):
    def test_no_file_keeps_default(self):
        with tempfile.TemporaryDirectory() as d:
            c = game_identity.apply(config(d))
            a3 = c['accounts'][1]
            self.assertEqual(a3['summoner_name'], '희옥')
            self.assertEqual(a3['world_arena_profile'], 'p3.json')
            self.assertNotIn('identity', a3)
            self.assertEqual(game_identity.scopes(c['accounts']), {})

    def test_selected_identity_overlays_only_its_slot(self):
        with tempfile.TemporaryDirectory() as d:
            c = game_identity.apply(config(d, {'account3': 'hunik'}))
            a2, a3 = c['accounts']
            self.assertEqual(a2['summoner_name'], '옥절')
            self.assertEqual(a3['summoner_name'], '훈익')
            self.assertEqual(a3['identity'], 'hunik')
            self.assertEqual(a3['dimension_auto_region'], 'karzhan')
            self.assertEqual(a3['exploration'], {'target': 'chaos5'})  # not overridden = kept
            # 희옥's roster is never used for 훈익's drafts.
            self.assertIsNone(a3['world_arena_profile'])
            self.assertNotIn('initial_flags', a3)
            self.assertEqual(game_identity.scopes(c['accounts']), {'account3': 'hunik'})

    def test_unknown_identity_refuses_to_start(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                game_identity.apply(config(d, {'account3': 'nobody'}))


class IdentityFlags(unittest.TestCase):
    def test_flags_split_but_slot_safety_shared(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d) / 'ledger.sqlite3')
            s.flag('account3', 'dungeon', 'death')
            s.flag('account3', 'world_arena_task', {'summary': {'played': 30}})
            s.flag('account3', 'manual_pause', False)
            s.scopes = {'account3': 'hunik'}
            self.assertIsNone(s.flag('account3', 'world_arena_task'))
            self.assertIsNone(s.flag('account3', 'dungeon'))
            s.flag('account3', 'dungeon', 'giant')
            s.flag('account3', 'manual_pause', True)   # a user stop holds the slot
            s.flag('account3', 'crystal_blocked', True)
            s.flag('account2', 'dungeon', 'death')      # other slots unaffected
            s.scopes = {}
            self.assertEqual(s.flag('account3', 'dungeon'), 'death')
            self.assertEqual(s.flag('account3', 'world_arena_task'), {'summary': {'played': 30}})
            self.assertTrue(s.flag('account3', 'manual_pause'))
            self.assertTrue(s.flag('account3', 'crystal_blocked'))
            self.assertEqual(s.flag('account2', 'dungeon'), 'death')
            self.assertEqual(s.db.execute("select value from account_flags where account='account3#hunik' and name='dungeon'")
                             .fetchone()[0], '"giant"')
            s.db.close()

    def test_initial_flags_fill_once(self):
        with tempfile.TemporaryDirectory() as d:
            c = game_identity.apply(config(d, {'account3': 'hunik'}))
            s = Store(Path(d) / 'ledger.sqlite3')
            s.scopes = game_identity.scopes(c['accounts'])
            game_identity.seed(s, c['accounts'][1])
            self.assertEqual(s.flag('account3', 'dungeon'), 'giant')
            s.flag('account3', 'dungeon', 'dragon')      # a later user choice is kept on restart
            game_identity.seed(s, c['accounts'][1])
            self.assertEqual(s.flag('account3', 'dungeon'), 'dragon')
            s.db.close()


class IdentityJournal(unittest.TestCase):
    def test_world_arena_day_count_is_per_game_account(self):
        with tempfile.TemporaryDirectory() as d:
            default = MatchJournal(game_identity.journal_path(d, {'id': 'account3'}))
            for n in range(30):
                default.record(f'm{n}', 'account3', '2026-12-09', 'victory', 30 - n, 29 - n)
            other = MatchJournal(game_identity.journal_path(d, {'id': 'account3', 'identity': 'hunik'}))
            self.assertEqual(other.summary('2026-12-09', 'account3')['played'], 0)
            other.record('h1', 'account3', '2026-12-09', 'defeat', 30, 29)
            self.assertEqual(default.summary('2026-12-09', 'account3')['played'], 30)
            self.assertEqual(default.summary('2026-12-09', 'account3')['losses'], 0)
            self.assertTrue((Path(d) / 'identity-hunik' / 'world-arena.sqlite3').is_file())
            default.db.close();other.db.close()


class IdentityDimension(unittest.TestCase):
    def run_auto(self, account):
        from swmanager.dimension import DimensionCycle
        requested = []
        w = SimpleNamespace(account=account, remote_ticket=None, name='3번 계정', id='account3',
                            store=SimpleNamespace(flag=lambda *a: None),
                            arena_cycle=SimpleNamespace(phase=''),
                            activity=SimpleNamespace(request=lambda cid, goal, cb: requested.append(goal),
                                                     task={}, save=lambda: None))
        cycle = DimensionCycle.__new__(DimensionCycle)
        cycle.w = w
        cycle.auto_ready = lambda o: True
        cycle.arena_first = lambda o, now: False
        o = SimpleNamespace(state='dungeon_home', facts={'red_energy': 500})
        self.assertTrue(cycle.consider_auto(o, 0))
        return requested

    def test_default_region_is_inferath(self):
        self.assertEqual(self.run_auto({}), ['dimension:inferath'])

    def test_identity_region(self):
        self.assertEqual(self.run_auto({'dimension_auto_region': 'karzhan'}), ['dimension:karzhan'])
        self.assertEqual(self.run_auto({'dimension_auto_region': 'bogus'}), ['dimension:inferath'])


ROOT = Path(__file__).resolve().parents[1]
HEEOK = ROOT / 'data-runtime/screens/5dc1d9fd00d14455a60e4bca148618cc/2b1cb1277e944f2cb596bb92b8cf2f7e.png'
HUNIK = ROOT / 'evidence/account3-hunik-roster-20261209/h7.png'
BOX = ROOT / 'evidence/account3-hunik-roster-20261209/h6.png'


class NicknameWatch(unittest.TestCase):
    """User 14:1x: "훈익이하다가 언제든 희옥으로 넘어갈수도있음 / 3번은 그럼 닉네임 인식해서 돌리게"."""

    def worker(self, d, identity=None, image=HUNIK, renamed=False):
        import shutil
        from PIL import Image
        # 12-10: 훈익 was renamed 칸다소바; these tests keep the old '훈익' picture (fixture) in a temporary folder.
        names = Path(d) / 'profiles/templates/identity'
        names.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'profiles/templates/identity/account3-default.png', names / 'account3-default.png')
        if not renamed and not (names / 'account3-hunik.png').exists():
            shutil.copy(ROOT / 'tests/fixtures/identity-account3-hunik-old.png', names / 'account3-hunik.png')
        acc = {'id': 'account3', 'summoner_name': '희옥', 'identities': {'hunik': {'summoner_name': '훈익'}}}
        if identity:
            acc.update(identity=identity, summoner_name='훈익', default_summoner_name='희옥')
        self.paused = []
        return SimpleNamespace(id='account3', account=acc, streak=2, operation=None,
                               cfg={'data_dir': str(d), '_config_path': str(Path(d) / 'manager-config.json')},
                               last_image=Image.open(image), store=SimpleNamespace(unresolved=lambda a: []),
                               pause=self.paused.append, challenge=SimpleNamespace(manager=None))

    def home(self):
        return SimpleNamespace(state='dungeon_home')

    def test_matching_nickname_does_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            w = self.worker(d, 'hunik', HUNIK)
            for t in (0, 30, 60):
                self.assertFalse(game_identity.watch(w, self.home(), t))
            self.assertEqual(self.paused, [])
            self.assertFalse((Path(d) / 'game-identity.json').exists())

    def test_heeok_back_switches_after_two_reads(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'game-identity.json').write_text('{"account3": "hunik"}', encoding='utf-8')
            w = self.worker(d, 'hunik', HEEOK)
            # design 40 (12-09 18:2x): another account's name holds village actions from the 1st read
            self.assertTrue(game_identity.watch(w, self.home(), 0))        # 1st read
            self.assertTrue(game_identity.watch(w, self.home(), 5))        # too soon: not read, still held
            self.assertEqual(self.paused, [])
            self.assertTrue(game_identity.watch(w, self.home(), 21))       # 2nd read -> switch
            self.assertEqual(self.paused, ['game_identity_switch'])
            self.assertEqual(game_identity.selected(d), {})                 # back to 희옥 (default)

    def test_hunik_detected_on_default(self):
        with tempfile.TemporaryDirectory() as d:
            w = self.worker(d, None, HUNIK)
            game_identity.watch(w, self.home(), 0)
            self.assertTrue(game_identity.watch(w, self.home(), 21))
            self.assertEqual(game_identity.selected(d), {'account3': 'hunik'})

    def test_no_switch_during_sale_or_purchase(self):
        with tempfile.TemporaryDirectory() as d:
            w = self.worker(d, None, HUNIK)
            w.operation = {'kind': 'sale'}
            game_identity.watch(w, self.home(), 0)
            self.assertTrue(game_identity.watch(w, self.home(), 21))       # held, but no switch
            self.assertEqual(self.paused, [])

    def test_other_screens_and_unknown_names_never_switch(self):
        with tempfile.TemporaryDirectory() as d:
            w = self.worker(d, None, BOX)                     # monster box: no name plate
            # design 40: unconfirmed records hold village actions for UNREAD_LIMIT unreadable reads, then go on
            held = [game_identity.watch(w, self.home(), t) for t in (0, 4, 8, 12, 16, 20, 24)]
            self.assertEqual(held, [True, True, True, True, False, False, False])
            w = self.worker(d, None, HUNIK)
            for t in (0, 21, 42):
                self.assertFalse(game_identity.watch(w, SimpleNamespace(state='running'), t))
            self.assertEqual(self.paused, [])

    def test_second_switch_within_ten_minutes_pauses(self):
        with tempfile.TemporaryDirectory() as d:
            w = self.worker(d, None, HUNIK)
            game_identity.watch(w, self.home(), 0); game_identity.watch(w, self.home(), 21)
            w = self.worker(d, 'hunik', HEEOK)
            game_identity.watch(w, self.home(), 0)
            self.assertTrue(game_identity.watch(w, self.home(), 21))
            self.assertEqual(self.paused, ['game_identity_loop'])
            self.assertEqual(game_identity.selected(d), {'account3': 'hunik'})   # unchanged

    def test_first_village_frame_after_a_pause_is_held(self):
        """12-10 22:28: resumed after 22 min (user switched to 희옥); the first village frame (streak 1) was not
        held and the arena drain started with 훈익's records. Now held until the name is read."""
        with tempfile.TemporaryDirectory() as d:
            w = self.worker(d, 'hunik', HUNIK)
            self.assertFalse(game_identity.watch(w, self.home(), 1000))     # confirmed
            w.streak = 1
            self.assertFalse(game_identity.watch(w, self.home(), 1001))     # confirmed: streak 1 acts as before
            w.last_image = __import__('PIL.Image', fromlist=['Image']).open(HEEOK)
            self.assertTrue(game_identity.watch(w, self.home(), 2400))      # resumed, streak 1: held
            w.streak = 2
            self.assertTrue(game_identity.watch(w, self.home(), 2401))      # read: 희옥 -> still held
            self.assertTrue(game_identity.watch(w, self.home(), 2422))      # 2nd read -> switch
            self.assertEqual(self.paused, ['game_identity_switch'])

    def test_village_waits_for_confirmation_after_a_pause_or_login_screen(self):
        """12-09 17:59: records 훈익, game 희옥 -> karzhan started before the 2nd read. Now: hold until confirmed."""
        with tempfile.TemporaryDirectory() as d:
            w = self.worker(d, 'hunik', HUNIK)
            self.assertFalse(game_identity.watch(w, self.home(), 1000))     # first read confirms 훈익
            self.assertFalse(game_identity.watch(w, self.home(), 1001))
            game_identity.watch(w, SimpleNamespace(state='startup_title'), 1002)   # a game reload
            w.last_image = __import__('PIL.Image', fromlist=['Image']).open(HEEOK)
            self.assertTrue(game_identity.watch(w, self.home(), 1003))      # 희옥 now: no village action
            w = self.worker(d, 'hunik', HUNIK)
            game_identity.watch(w, self.home(), 2000)
            self.assertFalse(game_identity.watch(w, self.home(), 2001))
            w.last_image = __import__('PIL.Image', fromlist=['Image']).open(HEEOK)
            self.assertTrue(game_identity.watch(w, self.home(), 2400))      # resumed after a pause: read now

    def test_accounts_without_identities_are_not_watched(self):
        with tempfile.TemporaryDirectory() as d:
            w = self.worker(d, None, HUNIK)
            w.account = {'id': 'account2', 'summoner_name': '옥절'}
            for t in (0, 21, 42):
                self.assertFalse(game_identity.watch(w, self.home(), t))


class HunikProfile(unittest.TestCase):
    def test_profile_loads_with_twelve_monsters(self):  # 2026-12-10 19:3x user favorites
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.world_arena import Controller
        spec = json.loads((ROOT / 'profiles/world-arena-account3-hunik.json').read_text(encoding='utf-8'))
        self.assertEqual(spec['account'], 'account3')
        self.assertEqual(len(spec['favorites']), 12)
        for cid in spec['favorites']:
            self.assertTrue((ROOT / spec['portraits'][cid]).exists(), cid)
        c = Controller('account3', spec['favorites'], data={}, planner=SkillPlanner.load(ROOT / spec['catalog']))
        self.assertEqual(c.favorites, spec['favorites'])
        with self.assertRaises(ValueError):
            Controller('account3', spec['favorites'][:5], data={})


if __name__ == '__main__':
    unittest.main()
