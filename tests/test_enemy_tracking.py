import json,unittest
from pathlib import Path
from unittest.mock import patch
import cv2
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.world_arena_screen import ArrowTargets
from rta_local.status_effects import DebuffReader

cv2.setNumThreads(1)


def enemy(identity,x,y,hp=1):
    return {'id':identity,'side':'enemy','hp':hp,'arrow':[x,y],
            'point':[x,y+125],'hp_box':[x-42,y+30,85,5]}


class EnemyTrackingRegression(unittest.TestCase):
    def setUp(self):
        self.adapter=WorldScreenAdapter.__new__(WorldScreenAdapter)
        self.adapter.account='account1'

    def track(self,units,match='match'):
        return self.adapter.track_enemy_targets(units,match)

    def test_missing_left_arrow_reindexes_legal_id_without_changing_uid(self):
        left,right=self.track([enemy('enemy:0',300,60),enemy('enemy:1',620,75)])
        current=enemy('enemy:0',623,70,.2)
        found=self.track([current])[0]
        self.assertEqual(found['uid'],right['uid'])
        self.assertNotEqual(found['uid'],left['uid'])
        self.assertEqual(found['id'],'enemy:0')
        self.assertEqual(found['point'],current['point'])
        returned=self.track([enemy('enemy:0',302,64),enemy('enemy:1',620,76)])
        self.assertEqual([u['uid'] for u in returned],[left['uid'],right['uid']])

    def test_current_hp_bar_can_bridge_arrow_to_health_fallback(self):
        old=self.track([enemy('enemy:0',300,60)])[0]
        fresh={'id':'enemy:hp:0','side':'enemy','hp':.1,'point':[291,169],
               'hp_box':[259,90,9,5]}
        found=self.track([fresh])[0]
        self.assertEqual(found['uid'],old['uid'])
        self.assertEqual(found['point'],fresh['point'])

    def test_opponent_turn_heal_and_sixty_second_gap_preserve_position(self):
        with patch('time.monotonic',return_value=1):
            old=self.track([enemy('enemy:0',300,60)])[0]['uid']
        with patch('time.monotonic',return_value=61):
            self.assertEqual(self.track([]),[])
            ally={'id':'ally:0','side':'ally','arrow':[300,250],'point':[300,375],'hp':.5}
            self.assertNotIn('uid',self.track([ally])[0])
            self.assertEqual(self.track([enemy('enemy:0',302,65,.8)])[0]['uid'],old)

    def test_duplicate_current_hp_assignments_are_ambiguous(self):
        self.track([enemy('enemy:0',300,60)])
        found=self.track([enemy('enemy:0',300,60),enemy('enemy:1',302,61)])
        self.assertTrue(all(u['uid'] is None for u in found))

    def test_two_possible_previous_positions_do_not_choose_a_uid(self):
        self.track([enemy('enemy:0',100,60),enemy('enemy:1',145,60)])
        self.assertIsNone(self.track([enemy('enemy:0',122,60)])[0]['uid'])

    def test_match_and_account_reset_scope(self):
        old=self.track([enemy('enemy:0',300,60)])[0]['uid']
        other=self.track([enemy('enemy:0',300,60)],'other')[0]['uid']
        self.assertNotEqual(old,other)
        self.adapter.account='account2'
        self.assertNotEqual(other,self.track([enemy('enemy:0',300,60)],'other')[0]['uid'])

    def test_reused_arrow_requires_an_independent_current_hp_anchor(self):
        old=self.track([enemy('enemy:0',300,60)])[0]['uid']
        cached=enemy('enemy:0',300,60)
        cached['_cached_arrow']=True
        del cached['hp_box']
        self.assertIsNone(self.track([cached])[0]['uid'])
        cached['hp_box']=[258,90,85,5]
        self.assertEqual(self.track([cached])[0]['uid'],old)

    def test_absent_invalid_and_unassociated_anchors_do_not_reuse_uid(self):
        old=self.track([enemy('enemy:0',300,60)])[0]['uid']
        for unit in ({'id':'enemy:0','side':'enemy','point':[300,185]},
                     {'id':'enemy:0','side':'enemy','arrow':[float('nan'),60]}):
            self.assertIsNone(self.track([unit])[0]['uid'])
        self.assertNotEqual(self.track([enemy('enemy:0',500,60)])[0]['uid'],old)

    def test_actual_saved_arrows_keep_uid_when_left_arrow_disappears(self):
        profile=json.loads((ROOT/'profiles/rta-local-account1.json').read_text('utf8'))
        arrows=ArrowTargets(Image.open(ROOT/profile['arrow_reference']),profile['arrow_boxes'])
        status=DebuffReader()
        folder=ROOT/'evidence/focus-fire-20261105'
        first=Image.open(folder/'0071.jpg')
        second=Image.open(folder/'0072.jpg')
        previous=self.track(status.read(first,arrows.describe(first,target_side='enemy')))
        current=self.track(status.read(second,arrows.describe(second,target_side='enemy')))
        self.assertGreaterEqual(len(previous),2)
        # 2026-11-10: frame 0072 shows four arrows (three sit behind buff icons); only one was read before.
        self.assertEqual(len(current),4)
        for unit in current:
            expected=min(previous,key=lambda u:abs(u['arrow'][0]-unit['arrow'][0]))
            if abs(expected['arrow'][0]-unit['arrow'][0])>25:continue
            self.assertIsNotNone(expected['uid'])
            self.assertEqual(expected['uid'],unit['uid'])     # the same enemy keeps its identity


if __name__=='__main__':
    unittest.main(verbosity=2)
