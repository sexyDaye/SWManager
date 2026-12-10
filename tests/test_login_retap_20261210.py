import unittest
from PIL import Image
from swmanager.startup_login import same_screen


class SameScreen(unittest.TestCase):
    # 2026-12-10 14:4x: a refused tap (frame older than 2 s after the OCR read) is re-sent only on the same screen.
    def test_same_still_screen(self):
        a = Image.new('RGB', (1920, 1080), (60, 40, 30))
        b = a.copy(); b.putpixel((5, 5), (255, 255, 255))
        self.assertTrue(same_screen(a, b))

    def test_changed_screen_is_not_tapped(self):
        a = Image.new('RGB', (1920, 1080), (60, 40, 30))
        b = Image.new('RGB', (1920, 1080), (200, 180, 160))
        self.assertFalse(same_screen(a, b))
        self.assertFalse(same_screen(a, None))
        self.assertFalse(same_screen(a, a.resize((1000, 562))))


if __name__ == '__main__':
    unittest.main()
