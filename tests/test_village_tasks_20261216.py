"""2026-12-16 design 44: village shop purchases and full-building collection (real frames 다에/옥절, 1000x562)."""
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager.village_tasks import VillageTaskCycle, VillageVision, decide

FIX = Path(__file__).parent / 'fixtures' / 'village-tasks-20261216'
img = lambda name: Image.open(FIX / name).convert('RGB')


def line(text, y):
    return {'text': text, 'words': [{'x': 0, 'y': y, 'width': 10, 'height': 10}]}


class Decide(unittest.TestCase):
    def test_scrolls(self):
        self.assertTrue(decide([line('신비의 소환서 x1', 0)], 0)[0])
        self.assertTrue(decide([line('빛과 어둠의 소환서 조각 x2', 0)], 0)[0])
        self.assertTrue(decide([line('전설의 소환서 조각 x2', 0)], 0)[0])
        self.assertTrue(decide([line('각인된 소환서', 0)], 0)[0])
        self.assertFalse(decide([line('미지의 소환서 x7', 0)], 0)[0])
        self.assertFalse(decide([line('소환서 조각 X10', 0), line('조각을 모두 모으면 불 속성 전투 매머드', 20)], 0)[0])
        # 2026-12-17 guild shop: '구매한 길드원 N/30' above the name is not the title (real OCR reads below).
        for header in ('매한길드원[071뙤', '된卜낄드원0/30', '구매한 길드원 2/30'):
            self.assertTrue(decide([line(header, 0), line('전설의 소환서 조각 x10', 20)], 0)[0], header)
        self.assertFalse(decide([line('구매한 길드원 0/30', 0), line('소환서 조각 X10', 20)], 0)[0])

    def test_runes(self):
        rune = lambda title, main, stars: decide([line(title, 0), line(main, 30), line('공격속도 +2', 60)], stars)[0]
        self.assertTrue(rune('봉인의 룬 (2)', '공격속도 +7', 6))
        self.assertTrue(rune('폭주의 룬 (4)', '치명 피해 +11%', 6))
        self.assertTrue(rune('절망의 룬 (6)', '체력 +8%', 6))
        self.assertTrue(rune('보호의 룬 (4)', '방어력 +8%', 6))
        self.assertFalse(rune('보호의 룬 (4)', '방어력 +8%', 5))        # 5 stars
        self.assertFalse(rune('보호의 룬 (3)', '방어력 +8%', 6))        # odd slot
        self.assertFalse(rune('보호의 룬 (2)', '체력 +360', 6))          # flat HP
        self.assertFalse(rune('보호의 룬 (2)', '공격력 +8%', 6))         # not in the user's list
        self.assertFalse(rune('보호의 룬 (2)', '공격속도 +7', None))     # stars unread


class Vision(unittest.TestCase):
    def setUp(self):
        self.v = VillageVision('profiles')

    def test_village_bubbles_and_chests(self):
        n = lambda name: VillageVision.norm(img(name))
        b = self.v.bubbles(n('dae-village-max.png'))
        self.assertEqual(sorted(x['kind'] for x in b), ['crystal', 'energy'])
        self.assertEqual(len(self.v.chests(n('dae-village-max.png'))), 2)
        self.assertEqual([x['kind'] for x in self.v.bubbles(n('dae-village-crystal-max.png'))], ['crystal'])
        self.assertEqual(self.v.bubbles(n('dae-village-collected.png')), [])     # crystal bubbles without MAX stay
        self.assertEqual([x['kind'] for x in self.v.bubbles(n('okjeol-village-energy-max.png'))], ['energy'])
        self.assertEqual(self.v.bubbles(n('okjeol-village-no-max.png')), [])     # energy bubble without MAX (zoom 0.9)
        self.assertEqual(len(self.v.chests(n('okjeol-village-no-max.png'))), 1)

    def test_shop_screens(self):
        n = lambda name: VillageVision.norm(img(name))
        self.assertEqual(self.v.shop(n('dae-magic-shop.png')), 'magic')
        self.assertEqual(self.v.shop(n('dae-guild-shop.png')), 'guild')
        self.assertIsNone(self.v.shop(n('dae-village-max.png')))
        self.assertIsNotNone(self.v.menu_buy(n('dae-menu-buy.png')))
        self.assertIsNone(self.v.menu_buy(n('dae-village-max.png')))
        for name in ('dae-popup-scroll.png', 'okjeol-popup-rune.png', 'okjeol-guild-popup.png'):
            p = self.v.popup(n(name))
            self.assertIsNotNone(p, name)
            self.assertEqual(self.v.currency(n(name), p['buy']), 'mana', name)
        self.assertIsNone(self.v.popup(n('dae-magic-shop.png')))
        c = self.v.confirm(n('dae-confirm.png'))
        self.assertTrue(c and c['mana_icon'])
        self.assertIsNone(self.v.confirm(n('dae-popup-scroll.png')))
        sold = n('dae-sold.png')
        self.assertTrue(self.v.sold(sold, 745, 302))
        self.assertFalse(self.v.sold(sold, 658, 302))

    def test_cell_stars(self):
        im = VillageVision.norm(img('dae-magic-shop.png'))
        stars = lambda cx, cy: self.v.cell_stars(im, cx, cy)
        self.assertEqual(stars(745, 187), 4)       # rune
        self.assertEqual(stars(658, 302), 3)       # rune
        self.assertEqual(stars(745, 302), 0)       # unknown scroll
        self.assertEqual(stars(658, 187), -1)      # monster (white stars)
        g = VillageVision.norm(img('dae-guild-shop.png'))
        self.assertEqual(self.v.cell_stars(g, 658, 232), 4)


class Store:
    def __init__(self):
        self.flags = {}

    def flag(self, wid, key, value=None):
        if value is None:
            return self.flags.get(key)
        self.flags[key] = value

    def unresolved(self, wid):
        return False


class Device:
    def __init__(self, image):
        self.image = image
        self.taps = []

    def capture(self):
        return self.image

    def tap(self, xy):
        self.taps.append(tuple(xy))


def worker(image):
    events = [threading.Event() for _ in range(3)]
    idle = SimpleNamespace(active=False, phase='', task={})
    w = SimpleNamespace(id='account1', cfg={'mode': 'live', 'stable_frames': 2, 'village_tasks': {'enabled': True}},
                        store=Store(), paused=events[0], emergency=events[1], stop=events[2], device=Device(image),
                        streak=5, remote_ticket=None, activity=idle, dimension_cycle=idle, tower_cycle=idle,
                        exploration_cycle=idle, arena_cycle=idle, world_boss=idle, world_cycle=None, operation=None,
                        expected=None, state='', mailbox_cycle=idle, daily_cycle=idle, paused_reason=None)
    w.pause = lambda reason: setattr(w, 'paused_reason', reason)
    v = VillageVision('profiles')

    def recognize(im):
        n = VillageVision.norm(im)
        busy = v.shop(n) or v.popup(n) or v.confirm(n)
        return SimpleNamespace(state='unknown' if busy else 'dungeon_home', facts={'menu': 'basic'})
    w.rec = SimpleNamespace(path=Path('profiles/account1.json'), recognize=recognize)
    return w


class Flow(unittest.TestCase):
    def run_flow(self, popup_title, crystals_after=904, popup_image=None):
        w = worker(img('dae-village-max.png'))
        c = VillageTaskCycle(w)
        answers = {'crystals': [line('904', 0)], 'popup': [line(popup_title, 0)],
                   'confirm': [line('18,300에 구입하시겠습니까?', 0)]}
        c.read = lambda image, kind, crop: answers[kind]
        clock = [100.0]

        def step(name):
            w.device.image = img(name)
            clock[0] += 2.0
            return c.tick_image(w.device.image, clock[0])
        self.assertTrue(step('dae-village-max.png'))           # start + first bubble
        self.assertTrue(c.task['enabled'])
        self.assertEqual(c.task['last_action'][:8], 'collect_')
        step('dae-village-crystal-max.png')
        self.assertEqual(c.task['last_action'], 'collect_crystal')
        step('dae-village-collected.png')                       # crystals read, chest tapped
        self.assertEqual(c.task['crystals'], 904)
        self.assertEqual(c.task['last_action'], 'shop_chest')
        step('dae-menu-buy.png')
        self.assertEqual(c.task['last_action'], 'shop_open')
        step('dae-magic-shop.png')                              # first wanted-looking cell: the scroll (0 stars)
        self.assertEqual(c.task['cell']['key'], '745,302')
        self.assertEqual(c.task['last_action'], 'shop_cell')
        for key, state in c.task['cells'].items():
            self.assertIn(state.split(' ')[0], {'skip', 'opened', 'sold'}, key)
        if popup_image is None:
            step('dae-popup-scroll.png')
        else:
            w.device.image = popup_image
            clock[0] += 2.0
            c.tick_image(popup_image, clock[0])
        return w, c, step

    def test_building_menu_is_not_dungeon_home(self):
        """12-17 10:09 다에: the recognizer reads the selected-building menu (구매/정보/편집) as 'unknown'."""
        w = worker(img('dae-village-collected.png'))
        v = VillageVision('profiles')
        home = w.rec.recognize
        w.rec.recognize = lambda im: (SimpleNamespace(state='unknown', facts={})
                                      if v.menu_buy(VillageVision.norm(im)) else home(im))
        c = VillageTaskCycle(w)
        c.read = lambda image, kind, crop: {'crystals': [line('904', 0)]}[kind]
        clock = [100.0]

        def step(name):
            w.device.image = img(name)
            clock[0] += 2.0
            return c.tick_image(w.device.image, clock[0])
        step('dae-village-collected.png')
        self.assertEqual(c.task['last_action'], 'shop_chest')
        self.assertEqual(w.rec.recognize(img('dae-menu-buy.png')).state, 'unknown')
        self.assertTrue(step('dae-menu-buy.png'))
        self.assertEqual(c.task['last_action'], 'shop_open')
        self.assertTrue(c.task['enabled'])

    def test_unwanted_item_is_cancelled(self):
        w, c, step = self.run_flow('미지의 소환서 x5')
        self.assertEqual(c.task['last_action'], 'popup_cancel')
        self.assertTrue(c.task['cells']['745,302'].startswith('skip'))
        self.assertIsNone(w.paused_reason)

    def test_wanted_item_is_bought_with_mana(self):
        w, c, step = self.run_flow('신비의 소환서 x1')
        self.assertEqual(c.task['last_action'], 'popup_buy')
        step('dae-confirm.png')
        self.assertEqual(c.task['last_action'], 'confirm_yes')
        self.assertEqual(c.task['cell']['price'], 18300)
        step('dae-sold.png')
        self.assertEqual(c.task['cells']['745,302'], 'bought')
        self.assertEqual(len(c.task['bought']), 1)

    def test_never_taps_refresh(self):
        w, c, step = self.run_flow('신비의 소환서 x1')
        for x, y in w.device.taps:
            self.assertFalse(x > 1500 and y < 260, (x, y))       # refresh button area (full res)


class Guards(unittest.TestCase):
    def test_disabled_and_busy(self):
        w = worker(img('dae-village-max.png'))
        w.cfg['village_tasks'] = {'enabled': False}
        self.assertFalse(VillageTaskCycle(w).tick_image(w.device.image, 100.0))
        w = worker(img('dae-village-max.png'))
        w.tower_cycle = SimpleNamespace(active=True)
        self.assertFalse(VillageTaskCycle(w).tick_image(w.device.image, 100.0))

    def test_crystal_drop_pauses(self):
        w = worker(img('dae-village-collected.png'))
        c = VillageTaskCycle(w)
        c.vision = VillageVision('profiles')
        c.task = {'enabled': True, 'started': time.time(), 'phase': 'village', 'bubbles_done': 0, 'chests_done': 3,
                  'bought': [], 'opened': '', 'crystals': 904}
        c.read = lambda image, kind, crop: [line('874', 0)]
        c.tick_image(w.device.image, 100.0)
        self.assertEqual(w.paused_reason, 'village_shop_crystal_changed')


def crystal_priced(name):
    """The real popup with the blue mana gem left of the price repainted as a red crystal."""
    import numpy as np
    v = VillageVision('profiles')
    im = img(name)
    a = np.asarray(im).copy()
    x, y = v.popup(VillageVision.norm(im))['buy']
    box = a[y + 2:y + 24, x - 72:x - 16]
    r, g, b = box[..., 0].astype(int), box[..., 1].astype(int), box[..., 2].astype(int)
    blue = (b > 150) & (r < 140)
    box[blue] = (225, 40, 130)
    return Image.fromarray(a)


class CrystalGuards(unittest.TestCase):
    """12-16 tower session: never pay with crystals (AGENTS.md); the shop buys with mana only."""
    def test_crystal_price_is_read_as_crystal(self):
        v = VillageVision('profiles')
        for name in ('dae-popup-scroll.png', 'okjeol-popup-rune.png', 'okjeol-guild-popup.png'):
            n = VillageVision.norm(crystal_priced(name))
            self.assertEqual(v.currency(n, v.popup(n)['buy']), 'crystal', name)

    def test_wanted_item_with_crystal_price_is_cancelled(self):
        w, c, step = Flow.run_flow(Flow(), '신비의 소환서 x1', popup_image=crystal_priced('dae-popup-scroll.png'))
        self.assertEqual(c.task['last_action'], 'popup_cancel')
        self.assertNotIn('confirm_yes', [a for a in c.task.get('actions', [])])
        self.assertEqual(c.task['bought'], [])

    def test_confirmation_mentioning_crystals_is_refused(self):
        w, c, step = Flow.run_flow(Flow(), '신비의 소환서 x1')
        self.assertEqual(c.task['last_action'], 'popup_buy')
        c.read = lambda image, kind, crop: [line('크리스탈 90개로 구입하시겠습니까?', 0)]
        step('dae-confirm.png')
        self.assertEqual(c.task['last_action'], 'confirm_no')
        self.assertEqual(c.task['bought'], [])


if __name__ == '__main__':
    unittest.main()
