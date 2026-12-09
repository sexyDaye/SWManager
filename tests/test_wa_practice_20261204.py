"""2026-12-04 22:4x World Arena 일반전 practice (user: "일반전 돌리면 월드아레나 날개없이도 밴픽해볼수있는데 … 검수 요청있을때까지
돌려줘요"). docs/okjeol/pick-plan-20261204.md '일반전 연습 시험', docs/design/09-world-arena.md 12-04 practice section."""
import json
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOBBY = ROOT / 'evidence/practice-20261204/lobby-0wings.png'


class PracticeBudget(unittest.TestCase):
    def budget(self, practice):
        from swmanager.world_arena import WingBudget
        b = WingBudget(account='account2')
        b.data.update(until_empty=True, practice=practice)
        return b

    def test_ranked_needs_a_wing_practice_does_not(self):
        self.assertFalse(self.budget(False).can_queue('account2', 0))
        self.assertTrue(self.budget(True).can_queue('account2', 0))
        self.assertTrue(self.budget(True).can_queue('account2', 30))

    def test_practice_result_keeps_the_wing_count(self):
        b = self.budget(True)
        b.reserve('m1', 0)
        with self.assertRaises(ValueError):
            b.settle('m1', -1, 'victory')
        self.assertTrue(b.settle('m1', 0, 'victory'))
        r = self.budget(False)
        r.reserve('m2', 5)
        with self.assertRaises(ValueError):
            r.settle('m2', 5, 'victory')          # ranked still needs the spent wing
        self.assertTrue(r.settle('m2', 4, 'defeat'))

    def test_controller_queues_only_on_the_matching_lobby_mode(self):
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.world_arena import Controller
        planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        fav = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']
        for practice, mode, ok in ((True, 'practice', True), (True, 'ranking', False), (False, 'practice', False)):
            c = Controller('account2', fav, planner=planner)
            c.budget.data.update(until_empty=True, practice=practice)
            frame = {'verified': True, 'account': 'account2', 'captured_at': 10.0, 'stage': 'lobby', 'match_id': 'm9',
                     'mode': mode, 'wings': 0 if practice else 3}
            action = c.plan(frame, 10.1)
            self.assertEqual(action is not None and action.kind == 'queue', ok, (practice, mode))


class PracticeLobbyControl(unittest.TestCase):
    """Real 옥절 lobby at 0/30 wings (22:29): the queue control is the green 일반전 button only in practice."""

    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.vision import Recognizer
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        cls.rec = Recognizer(ROOT / 'profiles/account2.json')

    def lobby(self, practice):
        from PIL import Image
        from swmanager.world_arena import Controller
        from swmanager.world_arena_adapter import WorldScreenAdapter
        from swmanager.world_arena_live import WorldVision
        c = Controller('account2', self.profile['favorites'], planner=self.planner)
        c.budget.data.update(until_empty=True, practice=practice)
        a = WorldScreenAdapter('account2', c, WorldVision(ROOT / 'profiles', self.rec.energy_bank), self.profile, ROOT)
        return a.describe(Image.open(LOBBY).convert('RGB'), time.monotonic())

    def test_practice_lobby_points_at_the_normal_match_button(self):
        f = self.lobby(True)
        self.assertEqual(f['stage'], 'lobby')
        self.assertEqual(f['wings'], 0)
        self.assertEqual(f['mode'], 'practice')
        self.assertEqual(f['controls']['queue'], [1655, 636])   # 1000-wide [862, 331] at 1920x1080

    def test_ranked_lobby_unchanged(self):
        f = self.lobby(False)
        self.assertEqual(f['mode'], 'ranking')
        self.assertEqual(f['controls']['queue'], [1657, 486])   # 1000-wide [863, 253]


class PracticeDraftAndResult(unittest.TestCase):
    """23:0x: the first 일반전 ran with every frame 'unknown' (draft title reads '일반전', the result has no
    '월드 아레나' panel). Real frames in evidence/practice-20261204."""
    FIX = ROOT / 'evidence/practice-20261204'

    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.vision import Recognizer
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        cls.rec = Recognizer(ROOT / 'profiles/account2.json')

    def adapter(self, practice=True):
        from swmanager.world_arena import Controller
        from swmanager.world_arena_adapter import WorldScreenAdapter
        from swmanager.world_arena_live import WorldVision
        c = Controller('account2', self.profile['favorites'], planner=self.planner)
        c.budget.data.update(until_empty=True, practice=practice,
                             pending={'id': 'm1', 'before': 0, 'queued_day': '2026-12-04'})
        return WorldScreenAdapter('account2', c, WorldVision(ROOT / 'profiles', self.rec.energy_bank), self.profile, ROOT)

    def describe(self, a, name):
        from PIL import Image
        image = Image.open(self.FIX / name).convert('RGB')
        a.describe(image, time.monotonic())
        time.sleep(1.2)                      # caption OCR is asynchronous
        return a.describe(image, time.monotonic())

    def test_practice_title_is_a_world_arena_draft(self):
        from PIL import Image
        from swmanager.world_arena_live import WorldVision
        from swmanager.world_arena_screen import normalized
        v = WorldVision(ROOT / 'profiles', self.rec.energy_bank)
        for name in ('draft-f01.png', 'draft-f13.png', 'draft-f19.png', 'draft-f28.png'):
            self.assertTrue(v.hit(Image.fromarray(normalized(Image.open(self.FIX / name).convert('RGB'))), 'world_title'), name)
        lobby = Image.fromarray(normalized(Image.open(self.FIX / 'draft-f05.png').convert('RGB')))
        self.assertFalse(v.hit(lobby, 'world_title'))

    def test_practice_pick_stage_is_read(self):
        f = self.describe(self.adapter(), 'draft-f13.png')
        self.assertEqual((f['stage'], f['verified'], f['pick_count']), ('pick', True, 2))
        self.assertTrue(f['available'])

    def test_practice_defeat_word_is_a_result(self):
        f = self.describe(self.adapter(), 'defeated.jpg')
        self.assertEqual((f['stage'], f['result']), ('result', 'defeat'))
        self.assertEqual(f['controls']['close_result'], [677, 156])   # fixture is 1000x562 (raw 1920: [1300, 300])

    def test_ranked_budget_ignores_the_centred_word(self):
        self.assertNotEqual(self.describe(self.adapter(False), 'defeated.jpg')['stage'], 'result')


import tests.test_world_arena_day_rollover as _rollover
TODAY, YESTERDAY = _rollover.TODAY, _rollover.YESTERDAY


class PracticeRestartBudget(unittest.TestCase):
    """23:17: the restart after two practice results raised world_arena_budget_history_mismatch (budget 2, ranked
    journal 0) and the whole manager failed to start. Practice results are not in the journal."""
    _R = _rollover.DayRolloverTests
    setUp, tearDown, record, task, cycle = _R.setUp, _R.tearDown, _R.record, _R.task, _R.cycle
    del _R

    def practice_task(self, account, date, completed, pending):
        t = self.task(account, date, completed)
        t['batch_request'] = {'id': 'b1', 'account': account, 'limit': 30, 'after_rowid': 0,
                              'requested_at': 1.0, 'until_empty': True, 'practice': True}
        t['controller']['budget'].update(until_empty=True, practice=True, pending=pending,
                                         results=['p%d' % i for i in range(completed)])
        if pending:
            t['controller']['pending_action'] = {'kind': 'queue', 'value': None, 'token': pending['id'] + ':queue'}
        return t

    def test_restart_with_practice_results_and_a_pending_queue(self):
        c = self.cycle('account1', self.practice_task('account1', TODAY, 2, {'id': 'q3', 'before': 0}))
        self.assertEqual(c.runtime.controller.budget.data['completed'], 2)
        self.assertEqual(c.runtime.controller.budget.data['pending']['id'], 'q3')

    def test_practice_batch_crosses_midnight(self):
        c = self.cycle('account1', self.practice_task('account1', YESTERDAY, 2, {'id': 'q3', 'before': 0}))
        self.assertEqual(c.task['day'], TODAY)
        self.assertEqual(c.runtime.controller.budget.data['completed'], 2)

    def test_ranked_mismatch_with_pending_still_rejected(self):
        t = self.practice_task('account1', TODAY, 2, {'id': 'q3', 'before': 5})
        t['batch_request']['practice'] = False
        t['controller']['budget']['practice'] = False
        with self.assertRaisesRegex(ValueError, 'world_arena_budget_history_mismatch'):
            self.cycle('account1', t)


if __name__ == '__main__':
    unittest.main()
