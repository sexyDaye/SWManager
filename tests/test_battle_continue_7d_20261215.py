"""2026-12-15 22:38 account2: the exploration-pause start dialog now says '7일간 다시 보지 않기'; its square moved
9 px right. The bot must read it, tick that square, then confirm (user: "담번에 발생하면 너가 7일닫기누르고 돌리도록")."""
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from swmanager.battle_continue import remember_facts

ROOT = Path(__file__).resolve().parents[1]
SHOT = ROOT / 'tests/fixtures/battle-continue-7d-20261215/account2-unchecked.png'


class SevenDayCheckboxTests(unittest.TestCase):
    def test_real_seven_day_label_unchecked_at_its_own_square(self):
        f = remember_facts(Image.open(SHOT).convert('RGB'), ROOT / 'profiles')
        self.assertEqual(f, {'remember_state': 'unchecked', 'remember_xy': [408.5, 292.5]})

    def test_tick_in_the_new_square_reads_checked(self):
        im = Image.open(SHOT).convert('RGB'); d = ImageDraw.Draw(im); sx, sy = im.size[0] / 1000, im.size[1] / 562
        d.line([(401 * sx, 292 * sy), (406 * sx, 298 * sy), (416 * sx, 285 * sy)], fill=(240, 200, 40), width=5)
        self.assertEqual(remember_facts(im, ROOT / 'profiles')['remember_state'], 'checked')

    def test_every_account_recognizes_the_dialog(self):
        from swmanager.vision import Recognizer
        im = Image.open(SHOT).convert('RGB')
        for n in (1, 2, 3):
            o = Recognizer(str(ROOT / f'profiles/account{n}.json')).recognize(im)
            self.assertEqual((o.state, o.facts.get('remember_state')), ('battle_continue_confirm', 'unchecked'), n)


if __name__ == '__main__':unittest.main()
