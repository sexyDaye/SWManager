from unittest.mock import patch
import unittest,copy
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer,Observation
import test_safety as fixture
ROOT=Path(__file__).resolve().parents[1]
class EnergyNoticeRouteTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.a=self.w.arena_cycle;self.w.streak=2
    def step(self,o,t):
        self.w.rec.observation=o;self.w.streak=2
        return self.a.tick(o,t)
    def test_actual_pointer_glow_modal_wins_over_preparation_at_all_sizes(self):
        im=Image.open(ROOT/'qa-native/energy-notice-0.1.64/actual-stop.png').convert('RGB')
        for account in (1,2):
            r=Recognizer(ROOT/f'profiles/account{account}.json')
            for size in (im.size,(937,527),(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_energy_notice',(account,size))
                self.assertEqual(o.facts['arena_action'],'close_energy_notice')
        # The fallback requires BOTH shortage lines and the close X.
        r.arena.rules={'dungeon_energy_notice_text':r.arena.rules['dungeon_energy_notice_text']}
        norm=im.resize((1000,562),Image.Resampling.LANCZOS)
        for anchor in r.arena.rules['dungeon_energy_notice_text']['anchors']:
            missing=norm.copy();missing.paste((70,44,26),tuple(anchor['roi']))
            self.assertNotEqual(r.arena.facts(missing).get('state'),'dungeon_energy_notice')
    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_explicit_dungeon_start_shortage_opens_verified_shop_without_return(self):
        w=self.w;w.remote_ticket={'id':'requested-death','action':'dungeon:death',
            'channel_repeat':True,'phase':'selected','expires':300}
        o=Observation('dungeon_energy_notice',{'arena_xy':[740,154],'charge_shop_xy':[405,349]}, {})
        self.assertTrue(self.step(o,100))
        self.assertEqual(w.last_action,'charge_shop')
        self.assertTrue(w.channel_charge_route)
        self.assertEqual(w.recharge_floor(),200)
        self.assertEqual(w.remote_ticket['phase'],'selected')
        self.assertFalse(self.a.energy_return)

    def test_verified_sale_and_shortage_returns_before_attempting_restart(self):
        w=self.w;w.crystal_blocked=True;w.expected={'finished_no_sale'}
        o=Observation('finished',{'arena_layout':'dungeon_energy_result','arena_xy':[934,80],'energy_shortage':'true','energy':'1'}, {})
        self.assertTrue(self.step(o,100));self.assertEqual(w.last_action,'close_energy_result')
        self.assertTrue(self.a.energy_return);self.assertIsNone(w.expected)
        home=Observation('dungeon_home',{'menu':'repeat','wings':0}, {})
        # 2026-11-09: no funds -> energy hold (Arena drain continues), not a pause.
        self.assertTrue(self.step(home,102));self.assertFalse(w.paused.is_set());self.assertTrue(self.a.energy_hold)
        self.assertFalse(self.a.energy_return);self.assertEqual(w.store.unresolved(w.id),[])
    def test_unsettled_rewards_purchase_and_usable_funds_keep_original_owner(self):
        o=Observation('finished',{'arena_layout':'dungeon_energy_result','arena_xy':[934,80]}, {})
        w=self.w;w.crystal_blocked=True
        self.assertFalse(self.step(o,100));self.assertFalse(self.f.adb.taps)
        w.expected={'finished_no_sale'};w.crystal_blocked=False
        self.assertFalse(self.step(o,102));self.assertFalse(self.f.adb.taps)
        w.crystal_blocked=True;w.remote_ticket={'action':'restart'}
        self.assertFalse(self.step(o,104));self.assertFalse(self.f.adb.taps)
        w.remote_ticket=None;w.store.begin(w.id,'purchase','s',90,1,90)
        self.assertFalse(self.step(o,106));self.assertFalse(self.f.adb.taps)
