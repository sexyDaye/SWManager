"""2026-11-18 23h: three challenge stops and unused upper skills (all accounts).

account1/account3: run-end overlay tapped while animating in -> unacknowledged stop.
account2: final defeat result rejected because a monster stood behind the caption.
All: an upper skill not shown as selected (or not aimable) waited out the turn timer.
"""
import tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PIL import Image
from rta_challenge import runtime
from rta_challenge.runtime import ChallengeVision, Planner
from rta_challenge.session import Session

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / 'qa-native/challenge-20261118/stops-20261118'
ACCOUNTS = ('account1', 'account2', 'account3')


class ResultCaption(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = ChallengeVision(ROOT)

    def test_final_defeat_with_monster_behind_caption_is_settled(self):
        im = Image.open(QA / 'account2-final-defeat-behind-caption.jpg')
        self.assertEqual(self.v.result(im)['result'], 'defeat')
        self.assertIsNone(self.v.run_end(im))

    def test_existing_results_and_run_end_unchanged(self):
        self.assertEqual(self.v.result(Image.open(QA / 'account1-defeat-result.jpg'))['result'], 'defeat')
        self.assertEqual(self.v.result(Image.open(QA / 'account1-victory-result.jpg'))['result'], 'victory')
        for name in ('account1-run-end-unacknowledged.jpg', 'account3-run-end-unacknowledged.jpg'):
            im = Image.open(QA / name)
            self.assertEqual(self.v.run_end(im)['stage'], 'challenge_run_end')

    def test_caption_glyphs_required_not_just_panel(self):
        ref = self.v.result_ref[124:151, 438:564]
        blank = ref * 0 + 40
        self.assertFalse(ChallengeVision.caption_match(blank, ref))
        self.assertTrue(ChallengeVision.caption_match(ref.copy(), ref))


class Harness(unittest.TestCase):
    def runner(self, frames, account, pending=None, current=True):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        r = runtime.Runner.__new__(runtime.Runner)
        r.session = Session(Path(tmp.name) / 's.json', account, None)
        if current:
            r.session.reserve(lives=1); r.session.data['current']['entered'] = True
        r.session.data['pending'] = pending
        r.entry = None; r.owner = SimpleNamespace(check=lambda: None)
        r.started = time.monotonic() - 10; r.last_progress = time.monotonic(); r.last_stage = None
        r.entry_gate = None; r.navigate_since = None
        r.evidence = Mock(); r.context = SimpleNamespace(data={'selection': None})
        r.planner = SimpleNamespace(choose=lambda f: ('close_run_end', None) if f['stage'] == 'challenge_run_end' else None)
        it = iter(frames)

        def capture():
            f = next(it, StopIteration)
            if f is StopIteration: raise KeyboardInterrupt
            return None, time.monotonic(), dict(f)
        r.capture = capture
        r.send = Mock(return_value=True)
        return r


RUN_END = {'stage': 'challenge_run_end', 'stage_id': 'challenge_run_end', 'verified': True,
           'result': 'defeat', 'controls': {'close_run_end': [1300, 300]}, 'match_id': 'm'}


class RunEndOverlay(Harness):
    def test_first_tap_waits_for_overlay_to_settle(self):
        for account in ACCOUNTS:
            r = self.runner([RUN_END] * 3, account)
            with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
            r.send.assert_not_called()
            r.run_end_seen = time.monotonic() - runtime.RUN_END_SETTLE_SECONDS - .1
            r.capture = self.runner([RUN_END] * 3, account).capture
            with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
            r.send.assert_called()
            self.assertEqual(r.send.call_args.args[0], ('close_run_end', None))

    def test_ignored_tap_is_retapped_only_on_the_same_verified_overlay(self):
        for account in ACCOUNTS:
            pending = {'action': ['close_run_end', None], 'at': time.monotonic() - runtime.RUN_END_RETAP_SECONDS - .1,
                       'stage_id': 'challenge_run_end', 'match_id': 'm'}
            r = self.runner([RUN_END, RUN_END], account, pending)
            with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
            r.send.assert_called_once()
            self.assertEqual(r.session.data['pending']['taps'], 2)

    def test_retap_limit_then_existing_unacknowledged_stop(self):
        pending = {'action': ['close_run_end', None], 'at': time.monotonic() - 40, 'taps': runtime.RUN_END_MAX_TAPS,
                   'stage_id': 'challenge_run_end', 'match_id': 'm'}
        r = self.runner([RUN_END] * 2, 'account1', pending)
        # 2026-11-20 user rule: an unconfirmed input no longer stops the match;
        # it is released (logged) and the next decision uses the fresh frame.
        with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
        self.assertEqual(r.session.data['unacknowledged'][0]['action'], ['close_run_end', None])

    def test_other_inputs_are_still_never_resent(self):
        pending = {'action': ['target', 'enemy:0'], 'at': time.monotonic() - 40, 'stage_id': 'turn:5', 'match_id': 'm'}
        turn = {'stage': 'turn', 'stage_id': 'turn:5', 'verified': True, 'own_turn': True, 'match_id': 'm'}
        r = self.runner([turn] * 2, 'account2', pending)
        with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
        self.assertEqual(r.session.data['unacknowledged'][0]['action'], ['target', 'enemy:0'])
        self.assertIsNone(r.session.data['pending'])


def decision(slot, skill_id, target):
    return SimpleNamespace(slot=slot, skill_id=skill_id, target_id=target, reason='test')


class SkillFallback(unittest.TestCase):
    def planner(self, selection=None, skills=None):
        api = SimpleNamespace(skills=skills or {'1046': {'target': 'ally'}, '1039': {'target': 'enemy'}, '1049': {'target': 'enemy'}})
        reader = SimpleNamespace(controller=SimpleNamespace(planner=api, data={'selection': selection}))
        return Planner(reader, None), reader.controller.data

    def frame(self, selected, **extra):
        return {'verified': True, 'own_turn': True, 'stage': 'turn', 'stage_id': 'turn:23', 'match_id': 'm',
                'selected_skill': selected, 'controls': {'target': {'enemy:0': [1, 1], 'ally:1': [2, 2]}}, **extra}

    def fake_decision(self, planner, f, only=None):
        if f.get('force_basic_attack'): return decision(1, 1039, 'enemy:0')
        if only == 1039: return decision(1, 1039, 'enemy:0')
        if only is None: return decision(3, 1049, 'enemy:0')
        return None   # upper skill: not aimable on this frame

    def test_unconfirmed_upper_skill_switches_to_basic_after_grace_all_accounts(self):
        for account in ACCOUNTS:
            with self.subTest(account=account), patch.object(runtime, 'catalog_decision', side_effect=self.fake_decision):
                p, data = self.planner()
                self.assertEqual(p.choose(self.frame(1)), ('skill', 3))
                self.assertIsNone(p.choose(self.frame(1)))            # inside the grace: keep waiting
                data['selection']['at'] -= runtime.SKILL_SELECTION_GRACE_SECONDS + .1
                # 23:36 Anavel: the first tap was dropped -> the same upper skill once more.
                self.assertEqual(p.choose(self.frame(1)), ('skill', 3))
                self.assertTrue(data['selection']['retapped']); self.assertIsNone(p.choose(self.frame(1)))
                data['selection']['at'] -= runtime.SKILL_SELECTION_GRACE_SECONDS + .1
                self.assertEqual(p.choose(self.frame(1)), ('target', 'enemy:0'))
                self.assertTrue(data['selection']['fallback']); self.assertEqual(data['selection']['slot'], 1)

    def test_confirmed_but_unaimable_skill_selects_basic_then_targets(self):
        with patch.object(runtime, 'catalog_decision', side_effect=self.fake_decision):
            p, data = self.planner({'token': 'm:turn:23', 'slot': 2, 'skill_id': 1046, 'at': time.time() - 5})
            self.assertEqual(p.choose(self.frame(2, valid_skill_targets={'1046': []})), ('skill', 1))
            self.assertEqual(p.choose(self.frame(1)), ('target', 'enemy:0'))

    def test_ally_skill_with_visible_ally_target_is_aimed(self):
        with patch.object(runtime, 'catalog_decision', return_value=decision(2, 1046, None)):
            p, _ = self.planner({'token': 'm:turn:23', 'slot': 2, 'skill_id': 1046, 'at': time.time()})
            self.assertEqual(p.choose(self.frame(2, valid_skill_targets={'1046': ['ally:1']})), ('target', 'ally:1'))

    def test_confirmed_enemy_skill_without_catalog_target_uses_lowest_hp_legal_enemy(self):
        skills = {'1134': {'target': 'enemy'}, '1127': {'target': 'enemy'}}
        for account in ACCOUNTS:
            with self.subTest(account=account), patch.object(runtime, 'catalog_decision', return_value=None):
                p, data = self.planner({'token': 'm:turn:23', 'slot': 2, 'skill_id': 1134, 'at': time.time()}, skills)
                f = self.frame(2, valid_skill_targets={'1134': ['enemy:0', 'enemy:2']},
                               enemies=[{'id': 'enemy:0', 'hp': .8}, {'id': 'enemy:2', 'hp': .3}])
                f['controls']['target'].update({'enemy:2': [3, 3]})
                self.assertEqual(p.choose(f), ('target', 'enemy:2'))
                self.assertNotIn('fallback', data['selection'])

    def test_fallback_happens_once_and_never_for_basic(self):
        with patch.object(runtime, 'catalog_decision', return_value=None):
            p, data = self.planner({'token': 'm:turn:23', 'slot': 1, 'skill_id': 1039, 'at': 0})
            self.assertIsNone(p.choose(self.frame(1)))
            data['selection'] = {'token': 'm:turn:23', 'slot': 1, 'skill_id': 1039, 'fallback': True, 'at': 0}
            self.assertIsNone(p.choose(self.frame(2)))


class RejectedBeforeSend(unittest.TestCase):
    def test_unsent_skill_tap_is_decided_again(self):
        for account in ACCOUNTS:
            with tempfile.TemporaryDirectory() as tmp:
                r = runtime.Runner.__new__(runtime.Runner)
                r.session = Session(Path(tmp) / 's.json', account, None)
                r.owner = SimpleNamespace(check=lambda: None)
                r.device = SimpleNamespace(tap=Mock(side_effect=RuntimeError('frame expired before send')))
                r.evidence = Mock()
                selection = {'token': 'm:turn:57', 'slot': 2, 'skill_id': 3152, 'at': time.time()}
                r.context = SimpleNamespace(data={'selection': selection}); r.session.data['selection'] = selection
                r.session.data['pending'] = {'action': ['skill', 2], 'at': 0, 'stage_id': 'turn:57', 'match_id': 'm'}
                with patch.object(runtime, 'expired_before_send', return_value=True):
                    self.assertFalse(r.send(('skill', 2), [1, 1], None, {'match_id': 'm'}))
                self.assertIsNone(r.context.data['selection']); self.assertIsNone(r.session.data['pending'])
                # a target that was rejected unsent keeps the selection (only the tap is redone)
                r.context.data['selection'] = dict(selection)
                with patch.object(runtime, 'expired_before_send', return_value=True):
                    r.send(('target', 'enemy:0'), [1, 1], None, {'match_id': 'm'})
                self.assertIsNotNone(r.context.data['selection'])


class PendingSkillRelease(Harness):
    def test_unconfirmed_skill_pending_is_released_on_same_turn(self):
        for account in ACCOUNTS:
            pending = {'action': ['skill', 3], 'at': time.monotonic() - runtime.SKILL_SELECTION_GRACE_SECONDS - .1,
                       'stage_id': 'turn:22', 'match_id': 'm'}
            turn = {'stage': 'turn', 'stage_id': 'turn:22', 'verified': True, 'own_turn': True, 'match_id': 'm', 'selected_skill': 1}
            r = self.runner([turn], account, pending)
            r.session.data['current']['id'] = 'm'
            with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
            self.assertIsNone(r.session.data['pending'])
            r.evidence.assert_any_call(None, turn, 'skill_selection_unconfirmed')
            r.send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
