"""2026-11-20 SWC Special Battle (all accounts): same challenge engine for
pick/ban/attack/result, separate records, buttons and commands."""
import json, tempfile, threading, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
from rta_challenge.session import Session, day
from swmanager.challenge import ChallengeService, swc_records, swc_line, SWC_DAILY
from swmanager.remote import parse_command, command_label

ROOT = Path(__file__).resolve().parents[1]
ACCOUNTS = ('account1', 'account2', 'account3')


def service(account, data_dir):
    flags = {}
    store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), v) if v is not None else flags.get((a, n)),
                            unresolved=lambda a: [])
    w = SimpleNamespace(id=account, name=account, store=store, account={'summoner_name': account},
                        cfg={'data_dir': str(data_dir)}, stop=threading.Event(), emergency=threading.Event())
    s = ChallengeService.__new__(ChallengeService)
    s.w = w; s.task = {}; s.thread = None; s.next_request = None; s.abort = threading.Event(); s.save = Mock()
    w.challenge = s
    return w, s


class Commands(unittest.TestCase):
    def test_kakao_commands_all_accounts(self):
        for n in (1, 2, 3):
            self.assertEqual(parse_command(f'{n}번 SWC 시작'), (f'account{n}', 'swc:start'))
            self.assertEqual(parse_command(f'{n}번 swc 스페셜배틀 중지'), (f'account{n}', 'swc:stop'))
        self.assertIn('20판', command_label('swc:start'))
        self.assertEqual(parse_command('2번 챌린지 시작'), ('account2', 'challenge:start'))


class Records(unittest.TestCase):
    def test_records_are_separate_from_challenge(self):
        data = Path(tempfile.mkdtemp())
        for account in ACCOUNTS:
            w, s = service(account, data)
            self.assertEqual(s.state_path('swc'), data / 'swc' / f'managed-{account}.json')
            self.assertEqual(s.state_path('challenge'), data / 'challenge' / f'managed-{account}.json')
            swc = Session(s.state_path('swc'), account, None, mode='swc')
            for result in ('victory', 'defeat', 'victory'):
                swc.reserve(); swc.settle(result); swc.lobby()
            r = swc_records(w)
            self.assertEqual((r['played'], r['wins'], r['losses'], r['remaining']), (3, 2, 1, SWC_DAILY - 3))
            self.assertIn('오늘 3/20판 2승 1패', swc_line(w))
            self.assertFalse(s.state_path('challenge').exists())
            with self.assertRaises(ValueError):
                Session(s.state_path('swc'), account, None)  # a challenge session never opens SWC records

    def test_task_mode_selects_records_path(self):
        w, s = service('account2', Path(tempfile.mkdtemp()))
        self.assertEqual(s.path.parent.name, 'challenge')
        s.task = {'mode': 'swc'}
        self.assertEqual(s.path.parent.name, 'swc')


class Switching(unittest.TestCase):
    def test_swc_request_while_challenge_runs_finishes_match_then_switches(self):
        for account in ACCOUNTS:
            w, s = service(account, Path(tempfile.mkdtemp()))
            s.task = {'enabled': True, 'mode': 'challenge'}
            s.thread = Mock(is_alive=Mock(return_value=True))
            done = Mock()
            s.request('cid', done, mode='swc')
            self.assertEqual(s.next_request[1], 'swc:start'); self.assertTrue(s.task['stop_requested'])

    def test_engine_routes_swc_actions(self):
        text = (ROOT / 'swmanager/engine.py').read_text(encoding='utf8')
        self.assertIn("if action=='swc:start':return challenge.request(command_id,callback,mode='swc')", text)


BAN = {'stage': 'ban', 'verified': True, 'own': ['29111', '28311', '13812', '25613', '32611'],
       'selected_ban': 'opponent:0', 'roster_identity_verified': True,
       'monster_ids': {'opponent:4': '27214', 'opponent:0': '16811', 'opponent:1': '33714', 'opponent:2': '32913', 'opponent:3': '17411'}}
LEADER = {'stage': 'leader', 'verified': True, 'remaining': ['29111', '28311', '13812', '32611'], 'selected_leader': '29111'}


class Stats(unittest.TestCase):
    def runner(self, path, account, mode):
        from rta_challenge.runtime import Runner
        r = Runner.__new__(Runner); r.session = Session(path, account, None, mode=mode)
        return r

    def play(self, r, result, ban=BAN, leader=LEADER):
        r.session.reserve(); r.note_draft(ban); r.note_draft(leader); r.session.settle(result); r.session.lobby()

    def test_draft_saved_per_match_and_stats_are_swc_only(self):
        from swmanager.challenge import swc_stats, swc_stats_text
        data = Path(tempfile.mkdtemp()); workers = []
        for account in ACCOUNTS:
            w, s = service(account, data); workers.append(w)
            swc = self.runner(s.state_path('swc'), account, 'swc')
            self.play(swc, 'victory'); self.play(swc, 'defeat')
            challenge = self.runner(s.state_path('challenge'), account, 'challenge')
            self.play(challenge, 'victory')  # must never enter SWC stats
            m = json.loads(s.state_path('swc').read_text(encoding='utf8'))['matches'][0]['draft']
            self.assertEqual(m['opponent'], ['16811', '33714', '32913', '17411', '27214'])
            self.assertEqual((m['our_ban'], m['their_ban'], m['leader']), ('16811', '25613', '29111'))
        st = swc_stats(workers)
        self.assertEqual((st['matches'], st['wins']), (6, 3))
        self.assertEqual(st['own']['29111'], [6, 3]); self.assertNotIn('25613', st['own'])  # banned one did not play
        self.assertEqual(st['opponent']['16811'], [6, 3]); self.assertEqual(st['their_bans'], {'25613': 6})
        self.assertIn('전체 6판 3승', swc_stats_text(workers))

    def test_status_shows_swc_title_and_today(self):
        from swmanager.reports import account_summary
        status = {'challenge': {'enabled': True, 'mode': 'swc', 'today_played': 3, 'today_wins': 2, 'today_losses': 1,
                                'played': 3, 'wins': 2, 'losses': 1}, 'state': 'challenge_turn'}
        c = account_summary(status, 0)
        self.assertEqual(c['title'], '월드아레나 · SWC 스페셜배틀'); self.assertIn('오늘 3/20판 · 2승 1패', c['progress'])
        status['challenge']['mode'] = 'challenge'
        self.assertEqual(account_summary(status, 0)['title'], '월드아레나 · 챌린지')


class PickOrderAndCounterPicks(unittest.TestCase):
    """2026-11-20 사용자: 픽 순서 로그 + 상대별 승률 데이터 + 상성 유리 픽."""

    # Real frame order of match 8c52f799 (account2, 2026-11-20), opponent ids added.
    FRAMES = [
        {'stage': 'pick', 'verified': True, 'own': [], 'opponent': ['opponent:3'], 'monster_ids': {'opponent:3': '17411'}},
        {'stage': 'opponent_pick', 'verified': True, 'own': ['29111', '25613'], 'opponent': ['opponent:3']},
        {'stage': 'pick', 'verified': True, 'own': ['29111', '25613'], 'opponent': ['opponent:0', 'opponent:1', 'opponent:3'],
         'monster_ids': {'opponent:0': '16811', 'opponent:1': '33714', 'opponent:3': '17411'}},
        {'stage': 'pick', 'verified': True, 'own': ['29111', '28311', '25613', '32611'],
         'opponent': ['opponent:0', 'opponent:1', 'opponent:2', 'opponent:3', 'opponent:4']},
        BAN, LEADER]

    def runner(self, path, account):
        from rta_challenge.runtime import Runner
        r = Runner.__new__(Runner); r.session = Session(path, account, None, mode='swc'); r.root = ROOT
        return r

    def test_pick_sequence_logged_in_order_all_accounts(self):
        from rta_challenge.swc_draft import append_pick_log
        data = Path(tempfile.mkdtemp())
        for account in ACCOUNTS:
            path = data / 'swc' / f'managed-{account}.json'
            r = self.runner(path, account); r.session.reserve()
            for f in self.FRAMES:
                r.note_draft(f)
            r.session.settle('victory')
            append_pick_log(path, r.session.data['matches'][-1], account)
            seq = r.session.data['matches'][-1]['draft']['sequence']
            self.assertEqual([(e['side'], e['id']) for e in seq],
                             [('opp', '17411'), ('own', '29111'), ('own', '25613'), ('opp', '16811'), ('opp', '33714'),
                              ('own', '28311'), ('own', '32611'), ('opp', '32913'), ('opp', '27214'), ('own', '13812')])
        lines = (data / 'swc' / 'pick-log.jsonl').read_text(encoding='utf8').splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(json.loads(lines[0])['result'], 'victory')

    def test_learned_matchups_move_the_ranking_and_reports_export(self):
        from rta_challenge.swc_draft import SwcDraft, export_report
        from swmanager.skill_catalog import SkillPlanner
        profile = json.loads((ROOT / 'profiles/world-arena-swc.json').read_text(encoding='utf8'))
        planner = SkillPlanner.load(ROOT / profile['catalog'])
        pool = profile['favorites']; opp = ['35012', '33812']
        base = SwcDraft(planner, matches=[]).pick([m for m in pool if m not in opp], [], opp, 1)[1]
        loser = base[0]
        bad = [{'result': 'defeat', 'draft': {'remaining': [loser], 'opponent': opp}} for _ in range(40)]
        moved = SwcDraft(planner, matches=bad).pick([m for m in pool if m not in opp], [], opp, 1)[1]
        self.assertNotEqual(moved[0], loser)  # 40 observed losses against these picks demote it
        folder = Path(tempfile.mkdtemp())
        rows = {'mode': 'swc', 'account': 'account1', 'matches': [
            {'id': str(i), 'result': 'victory' if i % 3 else 'defeat',
             'draft': {'remaining': ['18611', '29111'], 'opponent': ['35012', '33812'], 'sequence': [{'side': 'own'}]}}
            for i in range(6)]}
        (folder / 'managed-account1.json').write_text(json.dumps(rows), encoding='utf8')
        out, n = export_report(folder, {'18611': '물 선인'})
        self.assertEqual(n, 6)
        text = (out / 'matchups.csv').read_text(encoding='utf-8-sig')
        self.assertIn('물 선인,35012,6,4,66.7', text)
        self.assertIn('우리 선픽,6,4,66.7', (out / 'first-pick.csv').read_text(encoding='utf-8-sig'))

    POOL = ['29111', '18611', '33812', '35312', '17411', '13812']

    def planner(self, banned=()):
        from rta_challenge.runtime import Planner
        reader = SimpleNamespace(controller=SimpleNamespace(data={}, planner=SimpleNamespace(catalog={'monsters': {}, 'skills': {}})),
                                 favorites=list(self.POOL), swc_banned=set(banned))
        session = SimpleNamespace(data={}, save=Mock())
        return Planner(reader, session), session

    @staticmethod
    def frame(available, page_ids=None, stage_id='pick:0:1', **extra):
        return {'verified': True, 'stage': 'pick', 'stage_id': stage_id, 'match_id': 'm1', 'own_turn': True, 'own': [],
                'tentative': [], 'opponent': ['opponent:0'], 'available': available, 'pick_count': 1,
                'monster_ids': {'opponent:0': '35012'}, 'pool_page_ids': page_ids or available, 'size': [1920, 1080], **extra}

    def test_one_scan_per_match_then_best_seen_monster_is_found(self):
        for _ in ACCOUNTS:
            p, session = self.planner()
            p.swc = Mock(); p.swc.last = {}
            p.swc.pick.side_effect = lambda pool, *a: ('17411' if '17411' in pool else pool[0], pool[:1])
            page0 = self.frame(['29111', '18611', '33812']); page1 = self.frame(['35312', '17411', '13812'])
            self.assertEqual(p.choose(page0), ('scroll_pool', 'right'))      # scan only while the page map is unknown
            p.scrolled(page0, {'action': ['scroll_pool', 'right']}, True)
            self.assertEqual(p.choose(page1), ('scroll_pool', 'right'))
            p.scrolled(page1, {'action': ['scroll_pool', 'right']}, False)   # right edge
            self.assertEqual(p.choose(page1), ('pick', '17411'))              # best of everything seen
            # Next turn (21:30 rule): the overall best is on another page -> no swipe,
            # the best visible monster goes in at once.
            p.swc.pick.side_effect = lambda pool, *a: ('18611' if '18611' in pool else pool[0], pool[:1])
            nxt = self.frame(['35312', '13812'], page_ids=['35312', '17411', '13812'], stage_id='pick:2:3', own=['17411'])
            self.assertEqual(p.choose(nxt), ('pick', '35312'))

    def test_our_pick_turn_never_swipes(self):
        p, session = self.planner()
        p.swc = Mock(); p.swc.last = {}
        p.swc.pick.side_effect = lambda pool, *a: (('13812', ['13812']) if '13812' in pool else (pool[0], pool[:1]))
        session.data['swc_pool'] = {'match': 'm1', 'pages': {'0': {'ids': ['29111', '18611'], 'available': ['29111', '18611']},
                                                              '2': {'ids': ['13812'], 'available': ['13812']}},
                                    'index': 0, 'edge': 2, 'missing': [], 'nav': {}, 'scanned': True}
        self.assertEqual(p.choose(self.frame(['29111', '18611'])), ('pick', '29111'))

    def test_prebanned_monsters_are_never_chosen(self):
        p, session = self.planner(banned={'17411'})
        session.data['swc_pool'] = {'match': 'm1', 'pages': {}, 'index': 0, 'edge': 0, 'missing': [], 'nav': {}, 'scanned': True}
        p.swc = Mock(); p.swc.last = {}
        p.swc.pick.side_effect = lambda pool, *a: (pool[0], pool[:1])
        p.choose(self.frame(['17411', '29111', '18611']))
        self.assertNotIn('17411', p.swc.pick.call_args[0][0])

    def test_ban_priority_art_master_then_harg_and_always_ban(self):
        from rta_challenge.runtime import Planner
        for ids, want in (({'opponent:0': '35012', 'opponent:2': '23712', 'opponent:4': '21012'}, 'opponent:2'),
                          ({'opponent:0': '35012', 'opponent:3': '21012'}, 'opponent:3'),
                          ({}, 'opponent:0')):
            reader = SimpleNamespace(controller=SimpleNamespace(data={}, planner=SimpleNamespace(leader_candidates=lambda *a: [])))
            session = SimpleNamespace(data={}, save=Mock())
            pl = Planner(reader, session); pl.swc = Mock(); pl.swc.ban.return_value = 'opponent:1'
            f = {'verified': True, 'stage': 'ban', 'own_turn': True, 'match_id': 'm', 'opponent': [f'opponent:{i}' for i in range(5)],
                 'monster_ids': ids, 'roster_identity_verified': bool(ids), 'own': []}
            self.assertEqual(pl.choose(f), ('ban', want))

    def test_leader_rule_speed_then_hp_then_any(self):
        from swmanager.skill_catalog import best_leader
        C = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))['monsters']
        self.assertEqual(best_leader(C, ['28911', '13812', '16611', '21811']), '13812')   # 33% arena speed over water HP 50%
        self.assertEqual(best_leader(C, ['25011', '16111', '15712']), '25011')           # HP over crit
        self.assertIsNone(best_leader(C, ['35211', '28012']))                            # guild-only leads do not count

    def test_scroll_is_an_exact_slow_drag_inside_the_pool(self):
        from rta_challenge.runtime import point
        f = self.frame(['18611'])
        self.assertEqual(point(f, ('scroll_pool', 'right')), [[1632, 826], [503, 826]])
        self.assertEqual(point(f, ('scroll_pool', 'left')), [[503, 826], [1632, 826]])
        self.assertIsNone(point({**f, 'stage': 'turn'}, ('scroll_pool', 'right')))

    def test_swipe_keeps_the_fresh_frame_gate(self):
        import time
        from rta_challenge.runtime import RendererDevice
        from rta_local.device import DeviceError
        d = RendererDevice.__new__(RendererDevice)
        d.stop = threading.Event(); d.check_binding = Mock(); d.lock = threading.Lock(); d.timeout = 2
        d.max_frame_age = 1.0; d.command = Mock(); d.invalidate_prefetch = Mock()
        d.last_capture_at = time.monotonic() - 5
        with self.assertRaises(DeviceError):d.swipe([1632, 826], [503, 826])
        d.command.assert_not_called()
        d.last_capture_at = time.monotonic()
        d.swipe([1632, 826], [503, 826])
        self.assertEqual(d.command.call_args[0][0], ['shell', 'input', 'touchscreen', 'swipe', '1632', '826', '503', '826', '700'])


if __name__ == '__main__':
    unittest.main()


class PreBanAndThreat(unittest.TestCase):
    """2026-11-20 17:37: PRE-BAN monster picked (account1); Threat target missed (account2)."""
    E = ROOT / 'evidence/swc-20261120'

    def test_preban_tiles_are_not_pick_candidates(self):
        from swmanager.world_arena_screen import normalized
        from rta_challenge.swc_draft import PoolLearner
        n = normalized(Image.open(self.E / 'preban-pool-account1.jpg').convert('RGB'))
        banned = [(cx, cy) for cx in range(72, 1000, 84) for cy in (423, 505) if cx + 36 < 1000 and PoolLearner.banned_tile(n, cx, cy)]
        self.assertEqual(banned, [(72, 505), (240, 505), (576, 505)])   # the three dimmed no-entry tiles
        reader = SimpleNamespace(pool=lambda im, t, o: (['23115', '33812'], {'23115': [240, 505], '33812': [156, 505]}),
                                 pool_grid=lambda im: [], favorites=['23115', '33812'], identity=lambda tile: ('x', 1),
                                 root=ROOT, profile={'catalog': 'data-reference/swarfarm/catalog.json'}, portraits={})
        learner = PoolLearner(reader, tempfile.mkdtemp()).install()
        learner.learn = lambda im: None
        self.assertEqual(reader.pool(n, [], []), (['33812'], {'33812': [156, 505]}))

    def test_threat_enemy_is_the_only_target(self):
        from swmanager.world_arena_screen import ArrowTargets, normalized
        profile = json.loads((ROOT / 'profiles/world-arena-swc.json').read_text(encoding='utf8'))
        arrows = ArrowTargets(Image.open(ROOT / profile['arrow_reference']), profile['arrow_boxes'])
        units = arrows.describe(normalized(Image.open(self.E / 'threat-middle-enemy-account2.jpg').convert('RGB')), target_side='enemy')
        units = units if isinstance(units, list) else units.get('units', [])
        self.assertEqual([u['point'] for u in units], [[475, 162]])          # the middle enemy with Threat
        free = arrows.describe(normalized(Image.open(self.E / 'no-threat-account2.jpg').convert('RGB')), target_side='enemy')
        free = free if isinstance(free, list) else free.get('units', [])
        self.assertEqual(len(free), 3)                                        # Threat gone: three legal enemies


class SharedBattleEngine(unittest.TestCase):
    """2026-11-20 user items (one engine for SWC/World Arena/challenge)."""
    E = ROOT / 'evidence/swc-20261120'

    def panel(self, name):
        from swmanager.world_arena_screen import SkillPanel, normalized
        from swmanager.skill_catalog import SkillPlanner
        profile = json.loads((ROOT / 'profiles/world-arena-swc.json').read_text(encoding='utf8'))
        planner = SkillPlanner.load(ROOT / profile['catalog'])
        data = json.loads((self.E / f'{name}.json').read_text(encoding='utf8'))
        panel = SkillPanel(planner.catalog, ROOT / profile['skill_icons'], profile['favorites'])
        panel.monster_ids = list(data['session']['current']['draft']['remaining'])
        return panel.describe(normalized(Image.open(self.E / f'{name}.jpg').convert('RGB')))

    def test_cooldown_digits_no_longer_hide_the_actor(self):
        r = self.panel('turn-380-account3')            # skills 2/3 covered by cooldown digits
        self.assertTrue(r['verified']); self.assertEqual(r['actor_com2us_id'], '16115')
        self.assertEqual(r['ready_skills'], {1145: True})

    def test_totemist_fourth_skill_box_and_glow(self):
        lit = self.panel('turn-474-account3'); dim = self.panel('turn-195-account3')
        self.assertTrue(lit['ready_skills'].get(3222)); self.assertIn('4', lit['controls'])
        self.assertIs(dim['ready_skills'].get(3222), False)

    def test_self_skill_taps_the_green_caster_not_a_bar_guess(self):
        from rta_challenge.runtime import green_ally
        f = json.loads((self.E / 'elderhorn-self-account2.json').read_text(encoding='utf8'))['frame']
        self.assertEqual(green_ally(f, ['ally:0', 'ally:1'], f['controls']['target'], 'self'), 'ally:1')
        self.assertIsNone(green_ally({'allies': [{'id': 'ally:0', 'affinity': 'yellow'}, {'id': 'ally:1', 'affinity': 'yellow'}]},
                                     ['ally:0', 'ally:1'], {'ally:0': [1, 1], 'ally:1': [2, 2]}, 'self'))

    def test_wind_oracle_detonates_only_planted_bombs(self):
        from swmanager import world_arena as wa
        wa._BOMBS.clear()
        f = {'account': 'account1', 'match_id': 'm', 'stage_id': 'turn:10'}
        self.assertFalse(wa.bombs_planted(f))
        wa.note_bomb_skill(f, 1164, wa.BOMB_SKILLS['15713'])
        self.assertTrue(wa.bombs_planted({**f, 'stage_id': 'turn:14'}))
        wa.note_bomb_skill({**f, 'stage_id': 'turn:14'}, 1168, wa.BOMB_SKILLS['15713'])
        self.assertFalse(wa.bombs_planted({**f, 'stage_id': 'turn:15'}))

    def test_default_target_order_is_low_hp_first_everywhere(self):
        from swmanager.skill_catalog import SkillPlanner, UnitState
        planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        a = UnitState('a', 1); full = UnitState('full', 1, affinity='green'); low = UnitState('low', .1, affinity='red')
        d = planner.choose(21811, a, [a], [full, low], {1938: True})
        self.assertEqual(d.target_id, 'low')


class RunnerLockRelease(unittest.TestCase):
    def test_close_releases_the_account_lock_for_the_retry(self):
        import msvcrt
        from rta_challenge.runtime import Runner
        path = Path(tempfile.mkdtemp()) / 'account2.lock'
        r = Runner.__new__(Runner)
        r.lock_file = path.open('a+b'); r.lock_file.write(b'0'); r.lock_file.flush(); r.lock_file.seek(0)
        msvcrt.locking(r.lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        r.close(); r.close()                                   # idempotent
        again = path.open('a+b'); again.seek(0)
        msvcrt.locking(again.fileno(), msvcrt.LK_NBLCK, 1)     # the retry can take it now
        again.close()

    def test_service_always_closes_the_runner(self):
        text = (ROOT / 'swmanager/challenge.py').read_text(encoding='utf8')
        self.assertIn('try:runner.run(None);normal_end=True', text); self.assertIn("finally:getattr(runner,'close',lambda:None)()", text)


class PreBanScreen(unittest.TestCase):
    """2026-11-20 user rule: always PRE-BAN fire Art Master, else fire Harg."""

    def test_preban_screen_and_tiles(self):
        from rta_challenge.runtime import SwcVision
        f = SwcVision(ROOT).special(Image.open(ROOT / 'evidence/swc-20261120/preban-screen-account1.png').convert('RGB'))
        self.assertEqual(f['stage'], 'swc_preban')
        self.assertEqual(f['controls']['preban']['23712'], [1511, 357])
        self.assertIn('21012', f['controls']['preban'])
        self.assertIsNone(SwcVision(ROOT).special(Image.open(ROOT / 'evidence/swc-20261120/swc-lobby-20of20-account2.png').convert('RGB')))

    def test_planner_bans_art_master_then_confirms_else_harg(self):
        from rta_challenge.runtime import Planner
        for options, want in (({'23712': [1, 1], '21012': [2, 2]}, '23712'), ({'21012': [2, 2]}, '21012')):
            reader = SimpleNamespace(controller=SimpleNamespace(data={}, planner=SimpleNamespace(catalog={})))
            session = SimpleNamespace(data={'current': {'id': 'm1'}}, save=Mock())
            p = Planner(reader, session)
            f = {'verified': True, 'stage': 'swc_preban', 'controls': {'preban': options}}
            self.assertEqual(p.choose(f), ('preban', want))
            self.assertIsNone(p.choose(f))                       # wait 1.5 s for the selection to register
            session.data['swc_preban']['selected_at'] -= 2
            self.assertEqual(p.choose(f), ('confirm_preban', None))
            self.assertIsNone(p.choose(f))                       # confirmed
            session.data['swc_preban']['confirmed_at'] -= 4      # still PRE-BAN: 'not selected' popup
            self.assertEqual(p.choose(f), ('preban_popup_ok', None))
            self.assertEqual(p.choose(f), ('preban', want))      # select again


class PreBanStartsTheMatch(unittest.TestCase):
    def test_preban_screen_counts_as_entered_match(self):
        text = (ROOT / 'rta_challenge/runtime.py').read_text(encoding='utf8')
        self.assertIn("if stage in ('swc_preban','pick','opponent_pick','ban','leader','turn','result') and f.get('verified'):", text)

    def test_preban_frame_gets_the_match_id(self):
        text = (ROOT / 'rta_challenge/runtime.py').read_text(encoding='utf8')
        self.assertIn("if f.get('stage') in ('result','challenge_end_notice','challenge_run_end','swc_preban'):", text)


class SavedPageMap(unittest.TestCase):
    def test_saved_map_skips_the_scan_and_picks_at_once(self):
        from rta_challenge.runtime import Planner
        folder = Path(tempfile.mkdtemp())
        pool = [str(10000 + i) for i in range(45)]
        (folder / 'pool-pages.json').write_text(json.dumps({m: (0 if i < 20 else 1) for i, m in enumerate(pool)}), encoding='utf8')
        reader = SimpleNamespace(controller=SimpleNamespace(data={}, planner=SimpleNamespace(catalog={})), favorites=pool, swc_banned=set())
        session = SimpleNamespace(data={}, save=Mock(), path=folder / 'managed-account1.json')
        p = Planner(reader, session); p.swc = Mock(); p.swc.last = {}
        p.swc.pick.side_effect = lambda cands, *a: (cands[0], cands[:1])
        f = {'verified': True, 'stage': 'pick', 'stage_id': 'pick:0:1', 'match_id': 'm', 'own_turn': True, 'own': [], 'tentative': [],
             'opponent': [], 'available': pool[:20], 'pick_count': 1, 'monster_ids': {}, 'pool_page_ids': pool[:20], 'size': [1920, 1080]}
        self.assertEqual(p.choose(f), ('pick', pool[0]))       # no scan scroll


class PickWithinOneSecond(unittest.TestCase):
    def test_visible_top3_is_taken_without_a_page_move(self):
        from rta_challenge.runtime import Planner
        reader = SimpleNamespace(controller=SimpleNamespace(data={}, planner=SimpleNamespace(catalog={})), favorites=['a', 'b', 'c', 'd'], swc_banned=set())
        session = SimpleNamespace(data={'swc_pool': {'match': 'm', 'pages': {'1': {'ids': ['a'], 'available': ['a']}}, 'index': 0, 'edge': 1,
                                                    'missing': [], 'nav': {}, 'scanned': True}}, save=Mock())
        p = Planner(reader, session); p.swc = Mock(); p.swc.last = {}
        p.swc.pick.return_value = ('a', ['a', 'c', 'b'])          # best is off-page, #2 visible
        f = {'verified': True, 'stage': 'pick', 'stage_id': 'pick:0:1', 'match_id': 'm', 'own_turn': True, 'own': [], 'tentative': [],
             'opponent': [], 'available': ['b', 'c'], 'pick_count': 1, 'monster_ids': {}, 'pool_page_ids': ['b', 'c'], 'size': [1920, 1080]}
        self.assertEqual(p.choose(f), ('pick', 'c'))


class EngineFixes2135(unittest.TestCase):
    def test_defend_skill_is_not_offered_when_alone(self):
        from swmanager.skill_catalog import SkillPlanner, UnitState
        planner = SkillPlanner.load('profiles/world-arena-swc.json' and json.load(open('profiles/world-arena-swc.json', encoding='utf8'))['catalog'])
        enemies = [UnitState('enemy:0', .5), UnitState('enemy:1', .3)]
        alone = planner.choose('17411', UnitState('17411', float('nan')), [UnitState('ally:0', .8)], enemies, {1039: True, 1046: True})
        self.assertEqual(alone.slot, 1)
        pair = planner.choose('17411', UnitState('17411', float('nan')), [UnitState('ally:0', .8), UnitState('ally:1', .2)], enemies, {1046: True})
        self.assertIsNotNone(pair)

    def test_enemy_hp_keeps_the_lowest_reading_of_the_turn(self):
        from swmanager.world_arena_adapter import WorldScreenAdapter
        a = WorldScreenAdapter.__new__(WorldScreenAdapter)
        key = ('m', 290, '36515')
        first = a.turn_min_hp([{'side': 'enemy', 'hp': .06, 'point': [588, 367]}, {'side': 'enemy', 'hp': .26, 'point': [1505, 444]}], key)
        later = a.turn_min_hp([{'side': 'enemy', 'hp': .34, 'point': [592, 370]}, {'side': 'enemy', 'hp': .26, 'point': [1505, 444]}], key)
        self.assertEqual(later[0]['hp'], .06)
        nxt = a.turn_min_hp([{'side': 'enemy', 'hp': .34, 'point': [592, 370]}], ('m', 291, '36515'))
        self.assertEqual(nxt[0]['hp'], .34)   # a new turn starts fresh (heals happen between turns)

    def test_swc_ticket_popup_is_the_exhausted_dialog(self):
        from rta_challenge.notices import classify
        lines = [{'text': 'SWC 스페셜 배틀 출전권이 부족합니다.', 'words': [{'x': 300, 'y': 210, 'width': 400, 'height': 24}]},
                 {'text': '확인', 'words': [{'x': 475, 'y': 335, 'width': 50, 'height': 24}]}]
        f = classify(lines)
        self.assertEqual(f['stage'], 'challenge_exhausted')
        self.assertIn('confirm_quota', f['controls'])


class AimWhenSkillAlreadySelected(unittest.TestCase):
    def test_highlighted_skill_one_goes_straight_to_target(self):
        from rta_challenge.runtime import Planner
        import rta_challenge.runtime as rt
        decision = SimpleNamespace(slot=1, skill_id=5446, target_id='enemy:0', reason='r')
        reader = SimpleNamespace(controller=SimpleNamespace(data={'selection': None}, planner=SimpleNamespace(catalog={})))
        p = Planner(reader, SimpleNamespace(data={}, save=Mock()))
        f = {'verified': True, 'stage': 'turn', 'stage_id': 'turn:5', 'match_id': 'm', 'own_turn': True, 'selected_skill': 1}
        with unittest.mock.patch.object(rt, 'catalog_decision', return_value=decision):
            self.assertEqual(p.choose(f), ('target', 'enemy:0'))
            reader.controller.data['selection'] = None
            self.assertEqual(p.choose({**f, 'selected_skill': 2}), ('skill', 1))
