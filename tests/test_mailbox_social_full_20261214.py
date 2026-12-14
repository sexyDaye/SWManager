"""2026-12-14 15:20/15:50 희옥(account3): '모두 받기' on the social tab with hearts at the cap opened
'소셜 포인트 최대 보유량에 도달하여 더 이상 진행할 수 없습니다. [확인]'. The cycle tapped the mailbox X through it, the
screen stayed unknown and the account paused (unknown_screen_persisted) twice. Real frame from account3."""
import time
import unittest
from pathlib import Path

from PIL import Image

from swmanager.mailbox import MailVision, hour_slot
from test_mailbox_20261121 import FIX as MAIL_FIX, cycle, worker

FIX = Path(__file__).parent / 'fixtures' / 'mailbox-social-full-20261214'
FULL = lambda: Image.open(FIX / 'social-full-heeok.png').convert('RGB')
mail = lambda name: Image.open(MAIL_FIX / name).convert('RGB')


class Screen(unittest.TestCase):
    def test_notice_is_read_only_on_the_real_frame(self):
        v = MailVision('profiles')
        f = v.screen(FULL())
        self.assertEqual(f.get('state'), 'mail_social_full')
        self.assertTrue(abs(f['ok'][0] - 499) < 8 and abs(f['ok'][1] - 338) < 8, f['ok'])
        for name in sorted(p.name for p in MAIL_FIX.glob('*.png')):
            self.assertNotEqual(v.screen(mail(name)).get('state'), 'mail_social_full', name)


class Flow(unittest.TestCase):
    def started(self, image, opened, last):
        w = worker(image)
        w.cfg.pop('heart_purchase_enabled')      # live default: no heart purchase (12-10 rule)
        c = cycle(w)
        c.vision = MailVision('profiles')
        c.task = {'enabled': True, 'slot': hour_slot(), 'started': time.time(), 'phase': 'mail',
                  'done': ['general', 'guild', 'social'], 'purchases': 0, 'opened': opened, 'last_action': last,
                  'sent_social': True}
        return w, c

    def test_confirm_then_close_mailbox(self):
        w, c = self.started(FULL(), ['mailbox'], 'receive_hearts')
        self.assertTrue(c.tick_image(w.device.image, 100.0))
        self.assertEqual(c.task['last_action'], 'social_full_ok')
        self.assertTrue(abs(w.device.taps[-1][0] - 499) < 8 and abs(w.device.taps[-1][1] - 338) < 8, w.device.taps)
        self.assertTrue(c.task['social_full'])
        w.device.image = mail('mail-social-empty.png')
        self.assertTrue(c.tick_image(w.device.image, 103.0))
        self.assertEqual(c.task['last_action'], 'close_mailbox')
        self.assertEqual(c.task['phase'], 'return')

    def test_mailbox_x_sent_through_the_notice(self):
        """15:50 sequence: close_mailbox went out while the notice was up, so 'mailbox' left the opened list."""
        w, c = self.started(FULL(), [], 'close_mailbox')
        c.task['phase'] = 'return'
        self.assertTrue(c.tick_image(w.device.image, 100.0))
        self.assertEqual(c.task['last_action'], 'social_full_ok')
        self.assertIn('mailbox', c.task['opened'])
        w.device.image = mail('mail-social-empty.png')
        self.assertTrue(c.tick_image(w.device.image, 103.0))
        self.assertEqual(c.task['last_action'], 'close_mailbox')

    def test_foreign_notice_is_left_alone(self):
        w, c = self.started(FULL(), [], 'open_charge_shop')
        self.assertFalse(c.tick_image(w.device.image, 100.0))
        self.assertEqual(w.device.taps, [])

    def test_close_is_not_sent_while_the_notice_is_up(self):
        w, c = self.started(FULL(), ['mailbox'], 'receive_hearts')
        c.last_input = 99.0      # too soon for another tap
        self.assertTrue(c.tick_image(w.device.image, 99.5))
        self.assertEqual(w.device.taps, [])


class Leftover(unittest.TestCase):
    """15:56 희옥: give_up (time limit already passed at the restart) pressed '확인' and finished with the mailbox
    still open -> unknown screen, paused. The cycle's own mailbox is closed for 10 minutes after the task."""
    def finished(self, image, ago):
        w = worker(image)
        c = cycle(w)
        c.vision = MailVision('profiles')
        c.task = {'enabled': False, 'slot': hour_slot(), 'last_slot': hour_slot(), 'phase': 'complete',
                  'note': 'timeout', 'finished': time.time() - ago, 'done': ['social'], 'opened': ['mailbox'],
                  'last_action': 'social_full_ok'}
        return w, c

    def test_own_mailbox_left_open_is_closed(self):
        w, c = self.finished(mail('mail-social-empty.png'), 5)
        self.assertTrue(c.tick_image(w.device.image, 100.0))
        self.assertEqual(c.task['last_action'], 'close_mailbox')
        self.assertNotIn('mailbox', c.task['opened'])
        self.assertFalse(c.task['enabled'])
        self.assertFalse(c.tick_image(w.device.image, 103.0))      # no second close: it is no longer ours

    def test_notice_left_up_is_confirmed_first(self):
        w, c = self.finished(FULL(), 5)
        self.assertTrue(c.tick_image(w.device.image, 100.0))
        self.assertEqual(w.device.taps[-1][0] // 10, 49)

    def test_x_sent_before_the_notice_then_timeout(self):
        """Live 15:56 state: opened [] (the X had gone out), last input the notice's '확인'."""
        w, c = self.finished(mail('mail-social-empty.png'), 5)
        c.task['opened'] = []
        self.assertTrue(c.tick_image(w.device.image, 100.0))
        self.assertEqual(c.task['last_action'], 'close_mailbox')
        self.assertFalse(c.tick_image(w.device.image, 103.0))

    def test_old_leftover_is_dropped(self):
        w, c = self.finished(mail('mail-social-empty.png'), 700)
        self.assertFalse(c.tick_image(w.device.image, 100.0))
        self.assertEqual(w.device.taps, [])
        self.assertNotIn('mailbox', c.task['opened'])

    def test_village_clears_the_leftover(self):
        w, c = self.finished(mail('home-after-mail.png'), 5)
        self.assertFalse(c.tick_image(w.device.image, 100.0))
        self.assertEqual(w.device.taps, [])
        self.assertNotIn('mailbox', c.task['opened'])


if __name__ == '__main__':
    unittest.main()
