import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer


class LiveProfileTests(unittest.TestCase):
    def test_actual_account3_giant_title_is_distinct_from_dragon(self):
        base=Path(__file__).parents[1]
        rec=Recognizer(base/'profiles/account3.json')
        with Image.open(base/'qa-native/account3-general-20261030/giant-running.png') as image:
            for size in (image.size,(1280,720)):
                facts=rec.navigation.battle_context(image.convert('RGB').resize(size))
                self.assertEqual(facts['dungeon'],'giant');self.assertEqual(facts['difficulty'],'hard')
        with Image.open(base/'captures/running-account1.png') as image:
            self.assertNotEqual(rec.navigation.battle_context(image.convert('RGB')).get('dungeon'),'giant')
    def test_captured_screens_are_distinct(self):
        base = Path(__file__).parents[1]
        expected = {
            'finished-account1.png': 'finished', 'finished-account2.png': 'finished',
            'complete-thirty-account1.png': 'finished', 'complete-thirty-account2.png': 'finished',
            'finished-energy-shortage-account2.png': 'finished',
            'closed-settings-account2.png': 'sell_select', 'sale-step-account1.png': 'sell_confirm',
            'next-account2.png': 'sell_confirm', 'sale-step-account2.png': 'sold',
            'after-sale-account1.png': 'sold', 'restart-step-account1.png': 'restart',
            'after-sale-account2.png': 'restart', 'restart-step-account2.png': 'running',
            'running-account1.png': 'running', 'diagnostic-running-account1.png': 'running',
            'current-account2.png': 'unknown', 'stop-test-account1.png': 'dungeon_stop_confirm',
        }
        for account in ('account1', 'account2'):
            rec = Recognizer(base / 'profiles' / (account + '.json'))
            rec.validate_live(True, False)
            for file, state in expected.items():
                with self.subTest(account=account, file=file):
                    with Image.open(base / 'captures' / file) as image:
                        self.assertEqual(rec.recognize(image.convert('RGB')).state, state)

    def test_actual_workflow_screens_resize(self):
        base = Path(__file__).parents[1]
        rec = Recognizer(base / 'profiles' / 'account1.json')
        screens = {'finished-account1.png': 'finished', 'closed-settings-account2.png': 'sell_select',
                   'complete-thirty-account1.png': 'finished', 'complete-thirty-account2.png': 'finished',
                   'finished-energy-shortage-account2.png': 'finished',
                   'sale-step-account1.png': 'sell_confirm', 'sale-step-account2.png': 'sold',
                   'restart-step-account1.png': 'restart', 'restart-step-account2.png': 'running'}
        for file, state in screens.items():
            with Image.open(base / 'captures' / file) as image:
                for size in ((1280, 720), (2560, 1440)):
                    with self.subTest(file=file, size=size):
                        self.assertEqual(rec.recognize(image.resize(size)).state, state)

    def test_selected_and_sold_mark_facts(self):
        base = Path(__file__).parents[1]
        rec = Recognizer(base / 'profiles' / 'account1.json')
        with Image.open(base / 'captures' / 'closed-settings-account2.png') as image:
            self.assertEqual(rec.recognize(image).facts['targets'], '1')

    def test_energy_shortage_is_a_distinct_fact(self):
        base = Path(__file__).parents[1]
        for account in ('account1', 'account2', 'account3'):
            rec = Recognizer(base / 'profiles' / (account + '.json'))
            with Image.open(base / 'captures/finished-energy-shortage-account2.png') as image:
                o = rec.recognize(image)
                self.assertEqual(o.state, 'finished')
                self.assertEqual(o.facts['energy_shortage'], 'true')
            with Image.open(base / 'captures/complete-thirty-account2.png') as image:
                self.assertNotIn('energy_shortage', rec.recognize(image).facts)


if __name__ == '__main__':
    unittest.main()
