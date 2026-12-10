"""2026-12-10 22:52 account3 (user: "희옥계정 왜 멈췄니"): the heart quantity dialog stayed open for the whole
5-minute mailbox timeout. OCR jobs were keyed by the second and a result was taken only inside that second; one
OCR takes ~2 s now, so no result was ever used (a new OCR every 2 s, no '구매'). One job per kind now."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from swmanager import mailbox


class SlowJob:
    def __init__(self, result):
        self.result_value, self.finished = result, False

    def done(self):
        return self.finished

    def exception(self):
        return None

    def result(self):
        return self.result_value


class SlowPool:
    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args):
        job = SlowJob([{'text': '11 1000에 구입하시겠습니까?'}])
        self.jobs.append(job)
        return job


class SlowOcr(unittest.TestCase):
    def cycle(self):
        c = mailbox.MailboxCycle.__new__(mailbox.MailboxCycle)
        c.ocr_jobs = {}
        return c

    def test_result_finishing_seconds_later_is_used(self):
        pool = SlowPool()
        image = Image.new('RGB', (1920, 1080))
        with patch.object(mailbox, 'OCR_POOL', pool), patch.object(mailbox, 'ocr_sheet', lambda im, kind: im):
            c = self.cycle()
            self.assertIsNone(c.read(image, 'qty-100', 'qty'))       # submitted at second 100
            self.assertIsNone(c.read(image, 'qty-101', 'qty'))       # still running at second 101: no 2nd job
            self.assertEqual(len(pool.jobs), 1)
            pool.jobs[0].finished = True
            lines = c.read(image, 'qty-102', 'qty')                  # done at second 102: used
            self.assertEqual(mailbox.MailboxCycle.qty_price(lines), 1000)

    def test_reading_from_before_a_tap_is_dropped(self):
        pool = SlowPool()
        image = Image.new('RGB', (1920, 1080))
        with patch.object(mailbox, 'OCR_POOL', pool), patch.object(mailbox, 'ocr_sheet', lambda im, kind: im):
            c = self.cycle()
            c.read(image, 'qty-1', 'qty')
            c.last_input_mono = float('inf')                          # a +/- tap after the job was submitted
            pool.jobs[0].finished = True
            self.assertIsNone(c.read(image, 'qty-2', 'qty'))         # the old price is not used
            c.last_input_mono = 0.0
            self.assertIsNone(c.read(image, 'qty-3', 'qty'))         # a new reading starts
            self.assertEqual(len(pool.jobs), 2)


if __name__ == '__main__':
    unittest.main()
