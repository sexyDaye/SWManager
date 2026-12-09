import unittest
from swmanager.display_awake import display_awake, CONTINUOUS, DISPLAY_REQUIRED

class DisplayAwakeTests(unittest.TestCase):
    def test_request_and_restore_previous_thread_state(self):
        calls=[]
        def setter(flags):
            calls.append(flags)
            return CONTINUOUS | 1
        with display_awake(setter=setter):
            self.assertEqual(calls,[CONTINUOUS | DISPLAY_REQUIRED])
        self.assertEqual(calls[-1],CONTINUOUS | 1)

    def test_release_on_exception(self):
        calls=[]
        def setter(flags):
            calls.append(flags)
            return CONTINUOUS
        with self.assertRaises(RuntimeError):
            with display_awake(setter=setter):
                raise RuntimeError('GUI failure')
        self.assertEqual(calls,[CONTINUOUS | DISPLAY_REQUIRED,CONTINUOUS])

    def test_disabled_does_not_request_display(self):
        calls=[]
        with display_awake(False,setter=lambda flags:calls.append(flags)):
            pass
        self.assertEqual(calls,[])

    def test_failed_request_is_visible_and_does_not_enter_gui(self):
        with self.assertRaises(ValueError):
            with display_awake(setter=lambda flags:0):
                self.fail('failed request must not start GUI')
