"""2026-11-21 16:15 user: mailbox energy (general/guild '에너지 받기'), social '모두 받기', and
hearts >= 1000 -> yellow energy bought with hearts by setting the quantity gauge.
Real account3 screens; crystals are never spent."""
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager.mailbox import MailboxCycle, MailVision, SHOP_CARD, SHOP_CLOSE, ocr, ocr_sheet

FIX = Path(__file__).parent / 'fixtures' / 'mailbox-20261121'
img = lambda name: Image.open(FIX / name).convert('RGB')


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
        self.drags = []

    def capture(self):
        return self.image

    def tap(self, xy):
        self.taps.append(tuple(round(v * 1000 / 1920) if i == 0 else round(v * 562 / 1080) for i, v in enumerate(xy)))

    def drag(self, a, b, duration_ms=0):
        self.drags.append((a, b))


def worker(image, home_menu='repeat'):
    events = [threading.Event() for _ in range(3)]
    idle = SimpleNamespace(active=False, phase='')
    # 12-10 23:1x: heart purchases are off by default (user rule); these tests check the purchase path itself.
    w = SimpleNamespace(id='account3', cfg={'mode': 'live', 'stable_frames': 2, 'heart_purchase_enabled': True,
                                            'mailbox': {'enabled': True, 'heart_threshold': 1000}},
                        store=Store(), paused=events[0], emergency=events[1], stop=events[2],
                        device=Device(image), streak=5, remote_ticket=None, activity=idle, dimension_cycle=idle,
                        tower_cycle=idle, exploration_cycle=idle, arena_cycle=idle, world_boss=idle, world_cycle=None,
                        operation=None, expected=None, state='', observed_activity={}, paused_reason=None)
    w.pause = lambda reason: setattr(w, 'paused_reason', reason)

    def recognize(im):
        f = MailVision('profiles').home(im)
        home = bool(f['mail']) and not MailVision('profiles').screen(im)
        return SimpleNamespace(state='dungeon_home' if home else 'unknown',
                               facts={'menu': home_menu, 'facility_button': [572, 452]})
    w.rec = SimpleNamespace(path=Path('profiles/account3.json'), recognize=recognize)
    return w


def cycle(w):
    c = MailboxCycle(w)
    # OCR synchronously in tests (the live cycle runs it on a thread).
    c.read = lambda image, key, kind: ocr(ocr_sheet(image, kind))
    return c


class Screens(unittest.TestCase):
    def test_every_mailbox_and_shop_screen(self):
        v = MailVision('profiles')
        expect = {'mail-general-energy.png': ('mail_box', 'general', 1), 'mail-general-after.png': ('mail_box', 'general', 0),
                  'mail-guild-energy.png': ('mail_box', 'guild', 2), 'mail-guild-after.png': ('mail_box', 'guild', 0),
                  'mail-social-hearts.png': ('mail_box', 'social', 5), 'mail-social-empty.png': ('mail_box', 'social', 0)}
        for name, (state, tab, items) in expect.items():
            f = v.screen(img(name))
            self.assertEqual((f.get('state'), f.get('tab'), len(f.get('items', []))), (state, tab, items), name)
        for name in ('energy-dialog-general.png', 'energy-dialog-guild.png'):
            self.assertEqual(v.screen(img(name))['state'], 'mail_energy_dialog')
        self.assertEqual(v.screen(img('shop-hearts-820.png'))['state'], 'mail_shop')
        q = v.screen(img('heart-qty-1.png'))
        self.assertEqual((q['state'], q['heart_icon']), ('mail_qty', True))
        for name in ('home-repeat-menu.png', 'home-after-mail.png'):
            self.assertEqual(v.screen(img(name)), {}, name)
            self.assertTrue(v.home(img(name))['mail'])
        self.assertEqual(v.screen(Image.open('tests/fixtures/panel-20261121/maris-turn-start.png')), {})

    def test_ocr_reads_hearts_crystals_and_price(self):
        self.assertEqual(MailboxCycle.shop_counts(ocr(ocr_sheet(img('shop-hearts-820.png'), 'shop'))), (820, 2431))
        self.assertEqual(MailboxCycle.qty_price(ocr(ocr_sheet(img('heart-qty-1.png'), 'qty'))), 500)
        self.assertEqual(MailboxCycle.qty_price(ocr(ocr_sheet(img('heart-qty-6-red.png'), 'qty'))), 3000)
        self.assertFalse(MailboxCycle.price_red(MailVision.norm(img('heart-qty-1.png'))))
        self.assertTrue(MailboxCycle.price_red(MailVision.norm(img('heart-qty-6-red.png'))))


class Purchase(unittest.TestCase):
    def shop_cycle(self, hearts):
        w = worker(img('shop-hearts-820.png'))
        c = cycle(w)
        c.task = {'enabled': True, 'slot': 'x', 'started': time.time(), 'phase': 'shop', 'done': list('x'), 'purchases': 0}
        c.vision = MailVision('profiles')
        c.shop_counts = lambda lines: (hearts, 2431)
        return w, c

    def test_below_1000_hearts_closes_the_shop_without_buying(self):
        w, c = self.shop_cycle(820)
        c.shop(w.device.image, c.vision.screen(w.device.image), 100.0)
        self.assertEqual(len(w.device.taps), 1)
        self.assertLess(abs(w.device.taps[0][0] - SHOP_CLOSE[0]) + abs(w.device.taps[0][1] - SHOP_CLOSE[1]), 4)
        self.assertEqual(c.task['phase'], 'return')

    def test_hearts_open_only_the_heart_card(self):
        w, c = self.shop_cycle(2400)
        c.shop(w.device.image, c.vision.screen(w.device.image), 100.0)
        self.assertEqual(c.task['want'], 4)
        x, y = w.device.taps[0]
        self.assertLess(abs(x - SHOP_CARD[0]) + abs(y - SHOP_CARD[1]), 4)
        self.assertLess(x, 260)                      # crystal cards start at x ~285

    def qty_cycle(self, image, want, hearts):
        w = worker(img(image))
        c = cycle(w)
        c.vision = MailVision('profiles')
        c.task = {'enabled': True, 'slot': 'x', 'started': time.time(), 'phase': 'shop', 'done': [], 'purchases': 0,
                  'want': want, 'hearts': hearts, 'crystals': 2431}
        return w, c

    def test_quantity_is_raised_with_plus_not_dragged(self):
        w, c = self.qty_cycle('heart-qty-1.png', 4, 2400)
        c.quantity(w.device.image, c.vision.screen(w.device.image), 100.0)
        self.assertEqual(w.device.drags, [])
        self.assertEqual(c.task['last_action'], 'quantity_plus')

    def test_matching_white_price_buys_once(self):
        w, c = self.qty_cycle('heart-qty-1.png', 1, 1200)
        c.quantity(w.device.image, c.vision.screen(w.device.image), 100.0)
        self.assertEqual(c.task['last_action'], 'heart_buy')
        self.assertEqual((c.task['phase'], c.task['expect_hearts']), ('bought', 700))
        c.quantity(w.device.image, c.vision.screen(w.device.image), 110.0)
        self.assertEqual(sum(1 for _ in w.device.taps), 2)          # second frame: close, never buy twice
        self.assertNotEqual(c.task['last_action'], 'heart_buy')

    def test_red_price_never_buys(self):
        w, c = self.qty_cycle('heart-qty-6-red.png', 6, 3000)     # OCR 3000 but shown red (short)
        c.quantity(w.device.image, c.vision.screen(w.device.image), 100.0)
        self.assertEqual(c.task['last_action'], 'close_quantity')

    def test_unreadable_zero_hearts_closes_the_shop_without_buying(self):
        # 2026-12-06 18:00 account2: hearts 0 is not read by OCR (only crystals 612) -> 5-minute timeout every hour.
        image = img('shop-hearts-0-okjeol.png')
        self.assertEqual(MailboxCycle.shop_counts(ocr(ocr_sheet(image, 'shop'))), (None, 612))
        w = worker(image)
        c = cycle(w)
        c.task = {'enabled': True, 'slot': 'x', 'started': time.time(), 'phase': 'shop', 'done': [], 'purchases': 0}
        c.vision = MailVision('profiles')
        self.assertEqual(c.vision.screen(image)['state'], 'mail_shop')
        c.shop_counts = lambda lines: (None, 612)
        for now in (100.0, 102.0):
            c.shop(image, c.vision.screen(image), now)
        self.assertEqual(w.device.taps, [])                  # not yet: two unread frames
        c.shop(image, c.vision.screen(image), 104.0)
        self.assertEqual(len(w.device.taps), 1)
        self.assertLess(abs(w.device.taps[0][0] - SHOP_CLOSE[0]) + abs(w.device.taps[0][1] - SHOP_CLOSE[1]), 4)
        self.assertEqual((c.task['phase'], c.task['note']), ('return', 'hearts unread (no purchase)'))

    def test_unreadable_hearts_after_a_purchase_still_waits(self):
        w, c = self.shop_cycle(None)
        c.task.update(phase='bought', expect_hearts=700, crystals=2431, bought_energy=20)
        for now in (100.0, 102.0, 104.0, 106.0):
            c.shop(w.device.image, c.vision.screen(w.device.image), now)
        self.assertEqual(w.device.taps, [])

    def test_crystal_change_pauses(self):
        w, c = self.shop_cycle(2400)
        c.task.update(phase='bought', expect_hearts=1900, crystals=2431, bought_energy=20)
        c.shop_counts = lambda lines: (1900, 2341)
        c.shop(w.device.image, c.vision.screen(w.device.image), 100.0)
        self.assertEqual(w.paused_reason, 'mailbox_crystal_changed')


class MailFlow(unittest.TestCase):
    def test_general_guild_social_then_shop(self):
        w = worker(img('home-repeat-menu.png'))
        c = cycle(w)
        t = [1000.0]

        def step(name, expect):
            w.device.image = img(name)
            t[0] += 2
            c.tick_image(w.device.image, t[0])
            self.assertEqual(c.task.get('last_action'), expect, name)
        step('home-repeat-menu.png', 'open_mailbox')
        step('mail-general-energy.png', 'receive_energy_general')
        w.device.image = img('energy-dialog-general.png'); t[0] += 2; c.tick_image(w.device.image, t[0])
        self.assertEqual(len(w.device.drags), 1)                     # days gauge to its end
        step('energy-dialog-general.png', 'energy_receive')
        step('mail-general-after.png', 'energy_receive')             # no energy left -> tab done
        step('mail-general-after.png', 'tab_guild')
        step('mail-guild-energy.png', 'receive_energy_guild')
        w.device.image = img('energy-dialog-guild.png'); t[0] += 2; c.tick_image(w.device.image, t[0])
        step('energy-dialog-guild.png', 'energy_receive')
        step('mail-guild-after.png', 'energy_receive')
        step('mail-guild-after.png', 'tab_social')
        step('mail-social-hearts.png', 'receive_hearts')
        step('mail-social-empty.png', 'close_mailbox')
        self.assertEqual(c.task['phase'], 'shop')
        step('home-after-mail.png', 'open_charge_shop')


class Ownership(unittest.TestCase):
    """21:45: only windows the cycle opened itself are touched (20:39 account3 closed a
    shop/quantity window someone else had opened); the village check before a tap is cheap
    (21:00 account1: full recognition expired every input frame)."""
    def started(self, image, opened):
        w = worker(img(image))
        c = cycle(w)
        c.vision = MailVision('profiles')
        c.task = {'enabled': True, 'slot': mailbox_slot(), 'started': time.time(), 'phase': 'mail',
                  'done': [], 'purchases': 0, 'opened': opened}
        return w, c

    def test_foreign_shop_and_quantity_window_are_left_alone(self):
        for image in ('shop-hearts-820.png', 'heart-qty-1.png', 'mail-general-energy.png'):
            w, c = self.started(image, [])
            self.assertFalse(c.tick_image(w.device.image, 100.0), image)
            self.assertEqual(w.device.taps, [], image)

    def test_own_mailbox_is_handled(self):
        w, c = self.started('mail-general-energy.png', ['mailbox'])
        self.assertTrue(c.tick_image(w.device.image, 100.0))
        self.assertEqual(c.task['last_action'], 'receive_energy_general')

    def test_cheap_village_check(self):
        w, c = self.started('home-repeat-menu.png', [])
        t = time.perf_counter()
        self.assertTrue(c.home_check(img('home-repeat-menu.png')))
        self.assertLess(time.perf_counter() - t, .5)
        self.assertFalse(c.home_check(img('mail-general-energy.png')))
        self.assertFalse(c.home_check(img('shop-hearts-820.png')))


def mailbox_slot():
    from swmanager.mailbox import hour_slot
    return hour_slot()


class LoginRuleYields(unittest.TestCase):
    """16:32 live: the login 'close the launch mailbox' rule closed the mailbox the
    cycle had just opened (startup_mail_close every 2 s on all accounts)."""
    def test_startup_mail_is_left_to_the_running_mailbox_cycle(self):
        from swmanager.startup import handle, mailbox_owned
        from swmanager.vision import Observation
        w = worker(img('mail-general-energy.png'))
        w.mailbox_cycle = SimpleNamespace(task={'enabled': True, 'opened': ['mailbox']})
        o = Observation('startup_mail', {'startup_action': 'startup_mail_close', 'startup_xy': [904, 84]}, {})
        self.assertTrue(mailbox_owned(w, 'startup_mail'))
        self.assertFalse(handle(w, o, 0.0))
        self.assertEqual(w.device.taps, [])
        w.mailbox_cycle.task = {}
        self.assertFalse(mailbox_owned(w, 'startup_mail'))     # launch-time mailbox: still closed
        w.mailbox_cycle.task = {'enabled': True, 'opened': ['shop']}
        self.assertFalse(mailbox_owned(w, 'startup_mail'))     # 11-23 17:01: not opened by the cycle -> closed


if __name__ == '__main__':
    unittest.main()
