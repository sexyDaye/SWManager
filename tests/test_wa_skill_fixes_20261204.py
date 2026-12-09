"""Design 34 §7.16 F10/F11 (user 2026-12-04 00:3x "풍오라클은 폭탄 달고 3스 안 쓰는 이유가 있는 거니? … 불발 3번 부활
스킬도 안 쓰잖아 지금"), replayed on 옥절's real turn frames.

F10: the replay skill policy's probe 'could skill 3 be used?' erased the planted-bomb record, so 세아라 hit with skill 1
     after her bomb (19d73b98 T6/T11/T18). Probes no longer record, and a detonation ends the bomb only from the next turn.
F11: a dead ally has no HP bar, so 바네사 never saw one to revive (925c8cad T19/24/29/34 skill 1).
"""
import builtins
import json
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
EV = ROOT / 'data-runtime/world-arena-evidence'
_open = builtins.open


def _no_runtime_logs(path, *a, **k):
    # tests must not append to the live ML/draft logs (memory: tests touch live runtime)
    if 'live-turns' in str(path) or 'draft-reasons' in str(path):
        return _open('NUL', *a, **k)
    return _open(path, *a, **k)


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        cls.fav = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']

    def run_match(self, match, actor):
        from rta_local.policy import LocalController
        from swmanager import world_arena as wa
        wa._BOMBS.clear()
        folder = EV / match
        if not folder.exists():
            self.skipTest('evidence not kept: ' + match)
        c = LocalController('account2', self.fav, planner=self.planner)
        c.budget.reserve(match, 30)
        used = {}
        with mock.patch('builtins.open', _no_runtime_logs):
            for f in sorted(folder.glob('*.json')):
                fr = json.loads(f.read_text(encoding='utf8'))
                fr = fr.get('frame', fr)
                if fr.get('stage') != 'turn':
                    continue
                a = c.plan(dict(fr), fr.get('captured_at', 0) + .05)
                if a:
                    c.on_action_dispatched(a, fr)
                    c.acknowledge(a.token, True)
                sel = c.data.get('selection') or {}
                if fr.get('actor_com2us_id') == actor and sel.get('token', '').endswith(':' + fr['stage_id']):
                    used.setdefault(fr['stage_id'], sel.get('skill_id'))
        return used

    def test_seara_detonates_after_every_bomb(self):
        used = self.run_match('19d73b98081946b4a3f73c3f1aa7cb26', '15713')
        for plant, blow in (('turn:5', 'turn:6'), ('turn:10', 'turn:11'), ('turn:17', 'turn:18')):
            self.assertEqual(used.get(plant), 1164, plant)   # skill 2: bomb
            self.assertEqual(used.get(blow), 1168, blow)     # skill 3: detonate (was skill 1)

    def test_vanessa_revives_a_dead_ally(self):
        used = self.run_match('925c8cad406448c181d3168dfa179450', '13812')
        self.assertEqual(used.get('turn:3'), 1240)            # 4 allies alive: no revive
        self.assertEqual(used.get('turn:19'), 1243)           # 3 of 4 alive on this and the previous own turn


class BombRecord(unittest.TestCase):
    def setUp(self):
        from swmanager import world_arena as wa
        self.wa = wa
        wa._BOMBS.clear()
        self.f = {'account': 'account2', 'match_id': 'm', 'stage_id': 'turn:5'}

    def test_detonation_ends_the_bomb_from_the_next_turn(self):
        wa, f = self.wa, self.f
        wa.note_bomb_skill(f, 1164, wa.BOMB_SKILLS['15713'])
        t6 = {**f, 'stage_id': 'turn:6'}
        wa.note_bomb_skill(t6, 1168, wa.BOMB_SKILLS['15713'])
        self.assertTrue(wa.bombs_planted(t6))                 # re-deciding the same turn still sees it
        self.assertFalse(wa.bombs_planted({**f, 'stage_id': 'turn:7'}))

    def test_probe_does_not_record(self):
        src = (ROOT / 'swmanager/world_arena.py').read_text(encoding='utf8')
        self.assertIn('only_skill is None and record:note_bomb_skill', src)
        pol = (ROOT / 'rta_local/policy.py').read_text(encoding='utf8')
        self.assertIn('catalog_decision(self.planner,trial,record=False)', pol)
        self.assertIn('eng=catalog_decision(self.planner,frame,record=False)', pol)


class ReviveRule(unittest.TestCase):
    def controller(self):
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import LocalController
        planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        fav = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']
        return LocalController('account2', fav, planner=planner)

    def frame(self, turn, allies):
        return {'match_id': 'm', 'stage_id': 'turn:%d' % turn, 'actor_com2us_id': '13812',
                'ready_skills': {'1233': True, '1240': False, '1243': True},
                'monster_identity_verified': True, 'combat_state_verified': True,
                'actor_state': {'id': '13812', 'hp': None},
                'allies': [{'id': 'ally:%d' % i, 'hp': .8} for i in range(allies)],
                'enemies': [{'id': 'enemy:0', 'hp': .5}]}

    def test_one_short_turn_is_not_enough(self):
        c = self.controller()
        c.revive_dead_allies(self.frame(1, 4))
        out = c.revive_dead_allies(self.frame(2, 3))          # could be a missed HP bar
        self.assertEqual(out['ready_skills']['1233'], True)

    def test_two_short_turns_select_the_revive(self):
        c = self.controller()
        c.revive_dead_allies(self.frame(1, 4))
        c.revive_dead_allies(self.frame(2, 3))
        out = c.revive_dead_allies(self.frame(3, 3))
        self.assertEqual(out['ready_skills'], {'1233': False, '1240': False, '1243': True})
        self.assertTrue(any(u.get('alive') is False for u in out['allies']))

    def test_aiming_marks_arrow_allies_dead(self):
        c = self.controller()
        c.data['selection'] = {'token': 'm:turn:3', 'slot': 3, 'skill_id': 1243}
        out = c.revive_dead_allies(self.frame(3, 1))
        self.assertEqual([u['alive'] for u in out['allies']], [False])


class PoolVariant(unittest.TestCase):
    """F12: on the right pool page 물시즈카 25011 read as 풍기오우 25013 (two 25013 cells). Saved pages of all three
    accounts: true 25013 tiles measure -2.3..-2.6 (25013 minus 25011 colour distance), the misreads +1.04..+1.96;
    no other owned variant crosses the .8 margin (4,759 cells)."""

    def test_right_page_reads_shizuka(self):
        import glob
        from PIL import Image
        from swmanager.skill_catalog import SkillPlanner
        from swmanager.world_arena import Controller
        from swmanager.world_arena_adapter import WorldScreenAdapter
        from swmanager.world_arena_screen import normalized
        from swmanager.world_arena_live import WorldVision
        from swmanager.vision import Recognizer
        found = glob.glob(str(EV / 'df916d2c*' / '0007.jpg'))
        if not found:
            self.skipTest('evidence not kept')
        planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        ad = WorldScreenAdapter('account2', Controller('account2', profile['favorites'], planner=planner),
                                WorldVision(ROOT / 'profiles', Recognizer(ROOT / 'profiles/account2.json').energy_bank),
                                profile, ROOT)
        im = normalized(Image.open(found[0]).convert('RGB'))
        ad.pool_origin = 70
        ad.pool(im, [], [])
        ids = [i for i in ad.pool_page_ids if i]
        self.assertIn('25011', ids)
        self.assertEqual(ids.count('25013'), 1)


class CheckedVariant(unittest.TestCase):
    """F12b (01:01 옥절 da6a465b pick:2:3): checked 25011 tile read 25013 (gap .58 with the check mark) while the large
    portrait read 25011 -> tentative [25011, 25013], confirm disabled, 5th pick timed out."""

    def test_checked_tile_follows_the_portrait_variant(self):
        from swmanager.world_arena_adapter import WorldScreenAdapter as A
        self.assertEqual(A.reconcile_checked(['25013'], ['26113', '28915', '25011']), ['25011'])
        self.assertEqual(A.reconcile_checked(['25013'], ['26113', '25013']), ['25013'])     # read alike: unchanged
        self.assertEqual(A.reconcile_checked(['25013', '25011'], ['25011', '25013']), ['25013', '25011'])
        self.assertEqual(A.reconcile_checked(['16613'], ['25011']), ['16613'])              # other family: unchanged


if __name__ == '__main__':
    unittest.main()
