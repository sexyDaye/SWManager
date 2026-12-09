import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer,Observation
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]

class PromotionCloseTests(unittest.TestCase):
    def test_close_slot_is_independent_of_artwork(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        raw=Image.open(ROOT/'profiles/templates/dungeon/promotion_generic_live_20261016.png').convert('RGB')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_promotion');self.assertTrue(o.facts['close_verified'])
            self.assertLessEqual(max(abs(a-b) for a,b in zip(o.facts['close_xy'],[974,67])),2)
        n=raw.resize((1000,562),Image.Resampling.LANCZOS)
        # Replace the entire offer while retaining only the observed close slot.
        other=Image.new('RGB',n.size,(30,50,90));other.paste(n.crop((960,50,990,85)),(960,50))
        self.assertEqual(r.recognize(other).state,'dungeon_promotion')
        for image in (Image.new('RGB',n.size,(30,50,90)), n.copy()):
            image.paste((30,50,90),(953,45,996,90))
            self.assertNotEqual(r.recognize(image).state,'dungeon_promotion')
        moved=Image.new('RGB',n.size,(30,50,90));moved.paste(n.crop((960,50,990,85)),(900,150))
        self.assertNotEqual(r.recognize(moved).state,'dungeon_promotion')

    def test_crystal_wait_can_recover_for_close_but_explicit_stop_cannot(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.remote_ticket=None
        o=Observation('dungeon_promotion',{'close_verified':True,'close_xy':[974,67]}, {})
        w.rec.observation=o;w.pause('Insufficient crystals');w.next_recovery_check=0
        w.check_recovery(0);w.check_recovery(1)
        self.assertFalse(w.paused.is_set());self.assertTrue(w.crystal_blocked)
        w.pause('user_pause');w.next_recovery_check=0
        w.check_recovery(2);w.check_recovery(3)
        self.assertTrue(w.paused.is_set());self.assertEqual(f.adb.taps,[])

if __name__=='__main__':unittest.main()
