"""2026-12-16 09:18 옥절 하드 60층 패배: 보스 날개가 '시험의 탑 60층(Hard)' 글자 뒤를 덮어 제목 앞·뒤 견본이
.89~.92로 기준 미달 → 프레임마다 tower_defeat/unknown이 번갈아 재도전을 못 누르고 09:20 tower_unknown_screen.
변형 견본(victory_prefix_defeat_hard_60, victory_hard_suffix_defeat_60) 추가. 세 계정 프로필. 설계 08."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer, Observation

ROOT = Path(__file__).resolve().parents[1]


class HardSixtyDefeat(unittest.TestCase):
    def test_retry_screen_is_read_the_same_on_three_profiles(self):
        image = Image.open(ROOT / 'tests/fixtures/tower-defeat-20261216/account2-hard60-defeat.png').convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            o = Recognizer(ROOT / 'profiles' / (account + '.json')).recognize(image)
            self.assertEqual(o.state, 'tower_defeat', account)
            self.assertEqual((o.facts.get('retry_xy'), o.facts.get('mode'), o.facts.get('failed_floor')),
                             ([302, 305], 'hard', 60), account)


class BossBattleWithoutAutoLabel(unittest.TestCase):
    # 2026-12-16 10:23 다에 하드 60층: the boss layout (HP bar on top, 'Stage 60' moved down, no '자동 진행중' label)
    # with a partly emptied HP bar matched no battle rule -> 3 minutes unknown -> tower_unknown_screen.
    def test_boss_battle_is_a_battle_with_its_floor_on_three_profiles(self):
        image = Image.open(ROOT / 'tests/fixtures/tower-defeat-20261216/account1-hard60-boss-battle.png').convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            o = Recognizer(ROOT / 'profiles' / (account + '.json')).recognize(image)
            self.assertEqual((o.state, o.facts.get('floor')), ('tower_battle', 60), account)


class DefeatWaitClock(unittest.TestCase):
    # 2026-12-16 09:34 옥절 하드 60층: 2.5 minutes of unknown boss-fight frames, then the first DEFEATED frame
    # paused at once (tower_retry_controls_unverified) because it reused the battle's unknown clock.
    def setUp(self):
        import test_safety as fixture
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.t = self.w.tower_cycle
        self.t.task = {'enabled': True, 'target': 'both', 'mode': 'hard', 'verified_mode': 'hard', 'phase': 'battle',
                       'inflight': True, 'batch_start': 60, 'batch_end': 60, 'current_floor': 60, 'cleared': {'hard': 59}}

    def observed(self, state, facts):
        o = Observation(state, facts, {}); self.w.rec.observation = o; self.w.streak = 2; return o

    def test_defeated_animation_gets_its_own_clock_after_long_unknown_boss_fight(self):
        self.t.tick(self.observed('unknown', {}), 100)
        self.t.tick(self.observed('unknown', {}), 250)
        self.assertFalse(self.w.paused.is_set())
        wait = {'defeat_verified': True, 'mode': 'hard', 'failed_floor': 60}
        self.t.tick(self.observed('tower_defeat_wait', wait), 257)
        self.assertFalse(self.w.paused.is_set())
        self.t.tick(self.observed('tower_defeat_wait', wait), 300)
        self.assertFalse(self.w.paused.is_set())
        self.t.tick(self.observed('tower_defeat_wait', wait), 378)
        self.assertTrue(self.w.paused.is_set())


if __name__ == '__main__':
    unittest.main()
