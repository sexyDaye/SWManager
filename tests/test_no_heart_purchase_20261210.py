"""2026-12-10 23:1x user: "희옥계정봐봐 자꾸 저렇게 한번씩 쓸데없이 충전한다니까? 탐색전투아니면 구매하지말라고
예전부터 계속말해도 로직수정ㅇ르못하냐". 23:15:50 the hourly mailbox bought +40 energy for ♥1000 (heart purchase,
re-activated by the v1.4.8 OCR fix). No energy purchase outside exploration: the mailbox only receives, all accounts.
Only a top-level "heart_purchase_enabled": true turns heart purchases back on."""
import time
import unittest

from swmanager import crystal_policy
from swmanager.mailbox import MailVision

from test_mailbox_20261121 import cycle, img, worker


def off(w):
    w.cfg.pop('heart_purchase_enabled', None)
    return w


class Policy(unittest.TestCase):
    def test_default_and_old_option_do_not_allow(self):
        self.assertFalse(crystal_policy.heart_purchase_ok({}))
        self.assertFalse(crystal_policy.heart_purchase_ok({'mailbox': {'heart_purchase': True}}))
        self.assertFalse(crystal_policy.heart_purchase_ok({'heart_purchase_enabled': 'true'}))
        self.assertTrue(crystal_policy.heart_purchase_ok({'heart_purchase_enabled': True}))


class MailboxNeverBuys(unittest.TestCase):
    def test_after_the_mail_tabs_the_shop_is_not_opened(self):
        w = off(worker(img('home-repeat-menu.png')))
        c = cycle(w)
        t = [1000.0]
        for name in ('home-repeat-menu.png', 'mail-general-after.png', 'mail-general-after.png',
                     'mail-guild-after.png', 'mail-guild-after.png', 'mail-social-empty.png',
                     'mail-social-empty.png'):
            w.device.image = img(name)
            t[0] += 2
            c.tick_image(w.device.image, t[0])
        self.assertEqual(c.task['last_action'], 'close_mailbox')
        self.assertEqual(c.task['phase'], 'return')
        w.device.image = img('home-after-mail.png')
        t[0] += 2
        c.tick_image(w.device.image, t[0])
        self.assertNotEqual(c.task.get('last_action'), 'open_charge_shop')
        self.assertFalse(c.task.get('enabled'))                     # finished: received only

    def test_an_open_shop_is_closed_without_reading(self):
        w = off(worker(img('shop-hearts-820.png')))
        c = cycle(w)
        c.vision = MailVision('profiles')
        c.task = {'enabled': True, 'slot': 'x', 'started': time.time(), 'phase': 'shop', 'done': [], 'purchases': 0}
        c.read = lambda *a: self.fail('no OCR: nothing is bought')
        c.shop(w.device.image, c.vision.screen(w.device.image), 100.0)
        self.assertEqual((c.task['last_action'], c.task['phase']), ('close_shop', 'return'))

    def test_quantity_window_is_closed_never_bought(self):
        w = off(worker(img('heart-qty-1.png')))
        c = cycle(w)
        c.vision = MailVision('profiles')
        c.task = {'enabled': True, 'slot': 'x', 'started': time.time(), 'phase': 'shop', 'done': [], 'purchases': 0,
                  'want': 1, 'hearts': 1200, 'crystals': 2431}
        c.quantity(w.device.image, c.vision.screen(w.device.image), 100.0)
        self.assertEqual(c.task['last_action'], 'close_quantity')


if __name__ == '__main__':
    unittest.main()
