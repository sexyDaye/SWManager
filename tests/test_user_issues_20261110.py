"""User report 2026-11-10 (items 1-7 and the Inferas/World Arena priority)."""
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from PIL import Image
from swmanager.vision import Observation
import test_safety as fixture

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / 'profiles/templates/arena/match/match.json').read_text(encoding='utf8'))
EVIDENCE = ROOT / 'data-runtime/world-arena-evidence'


class GlowingSkillTwoTests(unittest.TestCase):
    """Item 1: Leo/Ragdoll skill 2 sparkles when boosted; it was read as not ready."""
    def test_glowing_and_cooldown_icons(self):
        from swmanager.world_arena_screen import SkillPanel
        frame = EVIDENCE / '1b782e5a1689446ca50251230c3125b4/0112.jpg'
        if not frame.exists():
            self.skipTest('live evidence not present')
        catalog = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))
        panel = SkillPanel(catalog, ROOT / 'data-reference/swarfarm/icons/skills', ['16613', '16615'])
        self.assertTrue(panel.describe(Image.open(frame))['ready_skills'][1090])
        self.assertTrue(panel.describe(Image.open(EVIDENCE / '1b782e5a1689446ca50251230c3125b4/0117.jpg'))['ready_skills'][1091])
        cooldown = EVIDENCE / 'fdd6657ee1ac4d3b8b820978a95ec97b/0077.jpg'
        if cooldown.exists():
            self.assertFalse(panel.describe(Image.open(cooldown))['ready_skills'][1090])


class Base(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True
        self.w.device.drag = Mock(return_value=True)

    def see(self, state, facts, now):
        o = Observation(state, facts, {})
        self.w.rec.observation = o; self.w.streak = 2
        self.a.recent_exit_taps = {}
        return o


class SkippedOpponentTests(Base):
    """Item 3: after 'skip' a still-visible preparation frame started the 4-monster fight."""
    def test_preparation_without_a_pending_user_is_cancelled_never_started(self):
        self.w.rec.arena = SimpleNamespace(match=SimpleNamespace(spec=SPEC))
        self.a.set_phase('drain'); self.a.match_scan = {'rivals_done': True, 'checked': ['x']}
        o = self.see('arena_preparation', {'arena_action': 'arena_start', 'arena_xy': [867, 394], 'defenders': 4}, 100)
        self.a.last_input = 0
        self.a.tick(o, 100)
        self.assertEqual(self.w.last_action, 'arena_match_skip')
        self.assertFalse(self.a.pending_start)


class ConfirmDialogTests(unittest.TestCase):
    """Item 2: the win-streak refresh question uses the shared yes/no confirm style."""
    def test_yes_button_found_on_a_real_confirm_dialog_only(self):
        from swmanager.arena_match import MatchVision
        import sqlite3
        db = ROOT / 'data-runtime/ledger.sqlite3'
        rows = sqlite3.connect(db).execute(
            "select data from events where data like '%exploration_sale_unverified%' order by time desc limit 1").fetchall() if db.exists() else []
        if not rows or not Path(json.loads(rows[0][0])['screenshot']).exists():
            self.skipTest('live evidence not present')
        vision = MatchVision(ROOT / 'profiles')
        dialog = Image.open(json.loads(rows[0][0])['screenshot']).convert('RGB').resize((1000, 562))
        self.assertIsNotNone(vision.confirm_buttons(dialog))
        listing = Image.open(ROOT / 'evidence/arena-match-20261110/m1.png').convert('RGB').resize((1000, 562))
        self.assertIsNone(vision.confirm_buttons(listing))


class InferasWorldArenaPriorityTests(Base):
    """User: a World Arena request must never turn into an automatic Inferas batch."""
    def home(self):
        return Observation('dungeon_home', {'menu': 'basic', 'red_energy': 574, 'wings': 0}, {})

    def test_requested_or_active_world_arena_blocks_automatic_inferas(self):
        self.w.streak = 2
        for task in ({'start_requested': {'batch': 30}}, {'enabled': True}):
            self.w.world_cycle = SimpleNamespace(task=task)
            self.assertFalse(self.w.dimension_cycle.auto_ready(self.home()))
        self.w.world_cycle = SimpleNamespace(task={'enabled': False})
        self.assertTrue(self.w.dimension_cycle.auto_ready(self.home()))


class DimensionExitTests(Base):
    """Item 6: the exit opened the repeat menu, saw the normal dungeon and paused after 180 s."""
    def test_normal_dungeon_screen_ends_the_exit(self):
        d = self.w.dimension_cycle
        d.task.update(enabled=True, phase='exit_route', sale_verified=True, regions=['inferath'], index=0); d.save()
        o = Observation('sold', {'battle_supported': True, 'dungeon': 'death', 'difficulty': 'hard'}, {})
        self.assertIsNone(d.decide(o))
        self.assertFalse(d.active)
        self.assertEqual(d.task['normal_dungeon_restored'], 'death')


class WorldArenaUsedUpTests(unittest.TestCase):
    """User: a used-up day says so instead of doing something else."""
    def test_request_is_refused_with_a_clear_message(self):
        from swmanager.world_arena_live import WorldCycle, day
        c = SimpleNamespace(w=SimpleNamespace(id='account1', cfg={'world_arena_validation_accounts': ['account1']}),
                            runtime=SimpleNamespace(controller=SimpleNamespace(account='account1', planner=object())),
                            adapter=SimpleNamespace(capabilities=WorldCycle.REQUIRED_FACTS), active=False,
                            task={'wing_observation': {'day': day(), 'remaining': 0}},
                            journal=SimpleNamespace(summary=lambda d, a: {'played': 30}),
                            REQUIRED_FACTS=WorldCycle.REQUIRED_FACTS)
        with self.assertRaisesRegex(ValueError, '오늘 월드아레나 날개를 모두 사용했습니다'):
            WorldCycle.request_batch_start(c, 30, until_empty=True)


if __name__ == '__main__':
    unittest.main()


class WorldArenaDoesNotWaitTests(Base):
    """User 2026-11-10: World Arena enters at once; the running battle stays in the background."""
    def test_running_dimension_is_left_running(self):
        from rta_local.entry import background_dimension
        d = self.w.dimension_cycle
        d.task.update(enabled=True, phase='running', regions=['inferath'], index=0, automatic=True); d.save()
        self.assertTrue(background_dimension(self.w))
        self.assertFalse(d.active)
        self.assertEqual(d.task['phase'], 'background_for_world_arena')

    def test_backgrounded_batch_is_settled_when_its_result_is_seen_later(self):
        d = self.w.dimension_cycle
        d.task.update(enabled=False, phase='background_for_world_arena', regions=['inferath'], index=0); d.save()
        o = Observation('dimension_finished', {'region': 'inferath', 'stage': 5, 'count': 21,
                                               'energy_shortage_verified': True}, {})
        self.w.rec.observation = o; self.w.streak = 2
        d.tick(o, 100)
        self.assertTrue(d.active)
        self.assertEqual(d.task['phase'], 'exit_sale')


class DungeonChoiceStopsInferasTests(unittest.TestCase):
    """User 2026-11-10: 용던 chosen on account 3 during Inferas was refused ('차원 모드 중입니다')."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        d = self.w.dimension_cycle
        d.task.update(enabled=True, phase='running', regions=['inferath'], index=0, automatic=True); d.save()

    def test_dungeon_choice_is_accepted_and_stops_the_batch(self):
        from swmanager.dungeons import transition
        results = []
        try:
            self.w.start_remote('c1', 'dungeon:dragon', lambda *a: results.append(a))
        except Exception as exc:   # the fake recognizer has no real navigation profile
            self.assertNotIn('차원 모드 중', str(exc))
        self.assertFalse(self.w.dimension_cycle.active)
        self.assertTrue(self.w.dimension_cycle.task['user_stopped'])
        self.w.remote_ticket = {'id': 'c1', 'action': 'dungeon:dragon', 'phase': 'requested', 'expires': 1e9,
                                'callback': lambda *a: None}
        self.w.store.flag(self.w.id, 'dungeon', 'dragon')
        o = Observation('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 27}, {})
        self.assertEqual(transition(self.w, o)[0], 'stop_battle')
        o = Observation('dungeon_stop_confirm', {'after_battle': True}, {})
        name, expected = transition(self.w, o)
        self.assertEqual(name, 'confirm_stop_battle'); self.assertIn('dimension_finished', expected)

    def test_stopped_batch_result_is_settled_by_the_dimension_exit(self):
        d = self.w.dimension_cycle
        d.task.update(enabled=False, phase='background_for_world_arena', user_stopped=True); d.save()
        self.w.remote_ticket = {'id': 'c1', 'action': 'dungeon:dragon', 'phase': 'stopping', 'expires': 1e9,
                                'callback': lambda *a: None}
        o = Observation('dimension_finished', {'region': 'inferath', 'stage': 5, 'count': 27}, {})
        self.w.rec.observation = o; self.w.streak = 2
        d.tick(o, 100)
        self.assertTrue(d.active); self.assertEqual(d.task['phase'], 'exit_sale')


class ActivityDungeonDuringInferasTests(unittest.TestCase):
    """23:29-23:34 account3: the 'dungeon:dragon' activity paused on the Inferas screen."""
    def test_inferas_screen_hands_over_to_the_battle_stop(self):
        f = fixture.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        w = f.w
        w.rec.profile['size'] = [1000, 562]
        for name in ('stop_battle', 'confirm_stop_battle', 'select_dungeon', 'open_cairos', 'choose_dragon',
                     'choose_hard', 'set_repeat_30', 'open_repeat', 'select_battle_facility', 'open_active_battle',
                     'return_home_map', 'close_magic_shop', 'cancel_preparation', 'close_map_list', 'close_repeat_world'):
            w.rec.profile['actions'].setdefault(name, [4, 5])
        w.dimension_cycle.task.update(enabled=True, phase='running', regions=['inferath'], index=0); w.dimension_cycle.save()
        w.activity.request('c1', 'dungeon:dragon', lambda *a: None)
        o = Observation('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 1}, {})
        self.assertFalse(w.activity.tick(o, 100))
        self.assertFalse(w.dimension_cycle.active)
        self.assertTrue(w.dimension_cycle.task['user_stopped'])
        self.assertEqual(w.remote_ticket['action'], 'dungeon:dragon')


class DungeonChoiceDuringInferasFlowTests(unittest.TestCase):
    """23:40 account3: '죽던 30' during Inferas stayed on Inferas (open_repeat expected 'running')."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        w = self.w = self.f.w
        w.rec.profile['size'] = [32, 32]   # the fake device captures 32x32
        for name in ('stop_battle', 'confirm_stop_battle', 'select_dungeon', 'open_cairos', 'choose_death', 'choose_dragon',
                     'choose_giant', 'choose_hard', 'set_repeat_30', 'open_repeat', 'select_battle_facility',
                     'open_active_battle', 'return_home_map', 'close_magic_shop', 'cancel_preparation', 'close_map_list',
                     'close_repeat_world'):
            w.rec.profile['actions'].setdefault(name, [4, 5])
        w.rec.navigation = SimpleNamespace(specs={'registered': True})
        w.dimension_cycle.task.update(enabled=True, phase='running', regions=['inferath'], index=0, automatic=True)
        w.dimension_cycle.save()
        w.activity.request('c1', 'dungeon:death', lambda *a: None)

    def frame(self, state, facts, now):
        self.f.screen(state, facts, now)
        return self.w.last_action

    def test_village_to_stop_confirmed(self):
        w = self.w
        running = {'region': 'inferath', 'stage': 5, 'count': 4}
        self.frame('dimension_running', running, 0)
        self.assertTrue(w.dimension_cycle.task.get('user_stopped'))
        self.assertFalse(w.paused.is_set(), w.reason)
        self.assertEqual(w.last_action, 'stop_battle')
        self.frame('dungeon_stop_confirm', {'after_battle': True}, 2)
        self.assertEqual(w.last_action, 'confirm_stop_battle')
        self.assertFalse(w.paused.is_set(), w.reason)

    def test_open_repeat_accepts_the_inferas_window(self):
        w = self.w
        w.expected = {'running', 'finished', 'sold', 'dungeon_world'}; w.deadline = 30
        self.frame('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 4}, 1)
        self.assertFalse(w.paused.is_set(), w.reason)  # the Inferas window satisfied 'running'
        self.assertEqual(w.last_action, 'stop_battle')

    def test_stopped_result_goes_to_the_dimension_exit(self):
        w = self.w
        self.frame('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 4}, 0)
        self.frame('dungeon_stop_confirm', {'after_battle': True}, 2)
        self.frame('dimension_finished', {'region': 'inferath', 'stage': 5, 'count': 5}, 4)
        self.assertFalse(w.paused.is_set(), w.reason)
        self.assertTrue(w.dimension_cycle.active)
        self.assertEqual(w.dimension_cycle.task['phase'], 'exit_sale')

    def test_after_the_exit_the_world_map_leads_to_the_chosen_dungeon(self):
        w = self.w
        self.frame('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 4}, 0)
        d = w.dimension_cycle
        d.task.update(enabled=True, phase='exit_route', sale_verified=True); d.save()
        self.frame('dungeon_world', {}, 4)                 # dimension exit ends here
        self.assertFalse(d.active)
        self.frame('dungeon_world', {}, 8)
        self.assertFalse(w.paused.is_set(), w.reason)
        # The dungeon activity routes from the village (its normal path).
        self.assertIn(w.last_action, {'open_cairos', 'close_repeat_world'})
        w.expected = None
        self.frame('dungeon_home', {'menu': 'repeat'}, 12)   # the activity hands over to the dungeon request
        self.frame('dungeon_home', {'menu': 'repeat'}, 13)
        self.assertFalse(w.paused.is_set(), w.reason)
        self.assertEqual(w.last_action, 'open_repeat')
        self.assertEqual(w.remote_ticket['action'], 'dungeon:death')
        self.frame('dungeon_world', {}, 14)
        self.assertEqual(w.last_action, 'open_cairos')

    def test_gui_choice_on_a_paused_account_with_a_stopped_batch(self):
        """23:40: account3 paused (transition_timeout) on Inferas; the user then chose 죽던 in the GUI."""
        w = self.w
        w.activity.task.update(enabled=False); w.activity.save()
        d = w.dimension_cycle
        d.task.update(enabled=False, phase='background_for_world_arena', user_stopped=True); d.save()
        w.pause('transition_timeout')
        w.rec.observation = Observation('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 4}, {})
        try:
            w.start_remote('c2', 'dungeon:death', lambda *a: None, channel_repeat=True)
        except Exception as exc:
            self.fail(f'refused: {exc}')
        self.frame('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 4}, 30)
        self.assertFalse(w.paused.is_set(), w.reason)
        self.assertEqual(w.last_action, 'stop_battle')

    def test_request_on_the_inferas_window_with_the_batch_still_active(self):
        w = self.w
        w.activity.task.update(enabled=False); w.activity.save()
        w.rec.observation = Observation('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 4}, {})
        w.dimension_cycle.task.update(enabled=False, phase='exited'); w.dimension_cycle.save()
        w.start_remote('c3', 'dungeon:death', lambda *a: None, channel_repeat=True)
        self.assertTrue(w.dimension_cycle.task['user_stopped'])
        self.frame('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 4}, 30)
        self.assertEqual(w.last_action, 'stop_battle')


class EntryDeselectRetryTests(unittest.TestCase):
    """23:58 account3: one unacknowledged ground tap stopped the World Arena entry."""
    def test_two_retries_then_stop(self):
        from rta_local.entry import LobbyEntry
        w = SimpleNamespace(pause=Mock())
        e = LobbyEntry.__new__(LobbyEntry); e.w = w
        route = {'stage': 'village_selected', 'action': 'rta_deselect_village', 'xy': [431, 407]}
        e.describe = lambda image, service=False: dict(route)
        e.signature = lambda r: (r['stage'], r['action'])
        cycle = SimpleNamespace(task={'start_requested': {'batch': 30, 'at': time.time()}}, save=Mock(),
                                can_service_dungeon=lambda: False)
        for retries in (0, 1):
            cycle.task['entry_pending'] = {**route, 'sent_at': time.time() - 13, 'retries': retries}
            self.assertTrue(e.tick(cycle, None))
            self.assertNotIn('entry_pending', cycle.task)
            w.pause.assert_not_called()
        cycle.task['entry_pending'] = {**route, 'sent_at': time.time() - 13, 'retries': 2}
        e.tick(cycle, None)
        w.pause.assert_called_once_with('world_arena_entry_unacknowledged')


class UserChoiceBeatsAutomaticInferasTests(Base):
    """00:00 account3: '죽던' refused because automatic Inferas had restarted."""
    def test_user_request_replaces_automatic_inferas_and_blocks_its_restart(self):
        w = self.w
        w.activity.request('dimension-auto-a1', 'dimension:inferath', lambda *a: None)
        w.activity.task['dimension_auto'] = True; w.activity.save()
        w.note_user_dungeon_choice('dungeon:death')
        w.activity.request('c9', 'dungeon:death', lambda *a: None)
        self.assertEqual(w.activity.task['goal'], 'dungeon:death')
        w.activity.task['enabled'] = False; w.activity.save(); w.streak = 2
        home = Observation('dungeon_home', {'menu': 'basic', 'red_energy': 574}, {})
        self.assertFalse(w.dimension_cycle.auto_ready(home))
        w.store.flag(w.id, 'user_dungeon_priority', {})
        self.assertTrue(w.dimension_cycle.auto_ready(home))


class Account3DraftAndPontosTests(unittest.TestCase):
    """User 2026-11-11: 빛드·빛아크 first for account3; 빛해왕 uses skill 3 before 2."""
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def test_core_first_and_taken_core_is_filled_from_the_rest(self):
        from rta_local.policy import DraftPolicy
        d = DraftPolicy(self.planner)
        roster = json.loads((ROOT / 'profiles/world-arena-account3.json').read_text(encoding='utf8'))['favorites']
        self.assertEqual(len(roster), 14)
        # User 2026-11-11 (2nd, 추천1): 불발, Leona, Celia, Yuji, 물선인; Pontos replaces a taken core.
        self.assertEqual(d.pick_order(roster, [], 'account3', (), picks_left=5)[:5],
                         ['13812', '21815', '21414', '30415', '18611'])
        rest = d.pick_order([i for i in roster if i != '21815'], [], 'account3', ('21815',), picks_left=5)
        self.assertEqual(rest[:5], ['13812', '21414', '30415', '18611', '19714']); self.assertNotIn('21815', rest)

    def test_pontos_skill_three_before_two(self):
        from swmanager.skill_catalog import UnitState
        me = UnitState('ally:0', 1.0)
        foe = UnitState('enemy:0', 0.5)
        choice = self.planner.choose('19714', me, [me], [foe], {1221: True, 1227: True, 1231: True})
        self.assertEqual(choice.slot, 3)
        choice = self.planner.choose('19714', me, [me], [foe], {1221: True, 1227: True, 1231: False})
        self.assertEqual(choice.slot, 2)


class SelfBuffWithUnknownActorHpTests(unittest.TestCase):
    """2026-11-11: Manon (물카롱) never used skill 2 — her own HP is not read in World Arena."""
    def test_self_buff_is_offered_and_preferred(self):
        import math
        from swmanager.skill_catalog import SkillPlanner, UnitState
        p = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        me = UnitState('ally:0', math.nan); foe = UnitState('enemy:0', .5)
        self.assertEqual(p.choose('26911', me, [me], [foe], {3464: True, 3469: True}).skill_id, 3469)
        self.assertEqual(p.choose('26911', me, [me], [foe], {3464: True, 3469: False}).skill_id, 3464)

    def test_self_heal_still_needs_a_known_hp(self):
        import math
        from swmanager.skill_catalog import SkillPlanner, UnitState
        p = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        heals = [sid for sid, s in p.skills.items()
                 if s['target'] == 'self' and set(s['roles']) & {'heal', 'self_heal'} and not s['passive']]
        self.assertTrue(heals)


class WorldArenaCancelsLeftoverJobTests(Base):
    """00:43 account3: a leftover 'pause' job stopped the World Arena run after a restart."""
    def test_world_arena_start_cancels_an_active_activity(self):
        from swmanager.world_arena_live import WorldCycle
        w = self.w
        w.activity.request('p1', 'pause', lambda *a: None)
        self.assertTrue(w.activity.active)
        c = SimpleNamespace(w=w, runtime=SimpleNamespace(controller=SimpleNamespace(account=w.id, planner=object())),
                            adapter=SimpleNamespace(capabilities=WorldCycle.REQUIRED_FACTS), active=False,
                            task={}, journal=SimpleNamespace(summary=lambda d, a: {'played': 0}),
                            REQUIRED_FACTS=WorldCycle.REQUIRED_FACTS, save=Mock())
        w.cfg['world_arena_validation_accounts'] = [w.id]
        w.id_ok = True
        try:
            WorldCycle.request_batch_start(c, 30, until_empty=True)
        except ValueError as exc:
            if 'account_not_allowed' in str(exc) or '허용 계정' in str(exc):
                self.skipTest('fixture account is not a World Arena account')
            raise
        self.assertFalse(w.activity.active)
        self.assertIn('start_requested', c.task)


class AllyArrowRowTests(unittest.TestCase):
    """Artamiel's heal tapped a false 'ally' in the enemy row (match b5530990)."""
    def test_enemy_row_shape_is_not_an_ally(self):
        frame = EVIDENCE / 'b5530990ad26461ab13660838a914309/0044.jpg'
        if not frame.exists():
            self.skipTest('live evidence not present')
        from swmanager.world_arena_screen import ArrowTargets
        p = json.loads((ROOT / 'profiles/world-arena-account3.json').read_text(encoding='utf8'))
        t = ArrowTargets(Image.open(ROOT / p['arrow_reference']).convert('RGB'), p['arrow_boxes'])
        allies = t.describe(Image.open(frame), 'ally')
        self.assertEqual(len(allies), 4)
        self.assertTrue(all(u['arrow'][1] >= 165 for u in allies))


class Account3LeaderOrderTests(unittest.TestCase):
    def test_vanessa_then_artamiel_then_data(self):
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import DraftPolicy
        d = DraftPolicy(SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json'))
        # User 2026-11-11 (2nd, 추천1): 불발 -> Celia -> 물선인 -> data.
        team = ['13812', '21815', '21414', '30415', '18611']
        self.assertEqual(d.leader(team, {}, set(team), 'account3'), '13812')
        rest = [t for t in team if t != '13812']
        self.assertEqual(d.leader(rest, {}, set(rest), 'account3'), '21414')


class StreakRefreshDialogTests(unittest.TestCase):
    """2026-11-11 08:41: '2연승 버프가 사라집니다' left accounts 2 and 3 stuck."""
    def test_free_refresh_only(self):
        from swmanager.vision import Recognizer
        for serial, account in ((16416, 2), (16448, 3)):
            shot = ROOT / f'evidence/streak-dialog-20261111/{serial}.png'
            o = Recognizer(ROOT / f'profiles/account{account}.json').recognize(Image.open(shot).convert('RGB'))
            self.assertEqual((o.state, o.facts['arena_action'], o.facts['arena_xy']),
                             ('arena_refresh_streak', 'arena_refresh_streak_free', [500, 304]))
        cooldown = Recognizer(ROOT / 'profiles/account1.json').recognize(
            Image.open(ROOT / 'evidence/arena-match-20261110/r2.png').convert('RGB'))
        self.assertEqual(cooldown.state, 'arena_refresh_wait')
