"""2026-12-16 design 44 C: daily mission score 100 (friend points + unknown-scroll summons), real 다에/옥절 frames."""
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager.daily_missions import MissionVision
from swmanager.mission_extras import ExtraVision, MissionExtras, parse_rows, parse_score

FIX = Path(__file__).parent / 'fixtures' / 'mission-extras-20261216'
img = lambda name: Image.open(FIX / (name + '.png')).convert('RGB')
ROUTE_DAE = [[729, 260, 417, 260], [729, 130, 417, 443], [599, 338, 599, 234]]


def line(text, y=0, x=0):
    return {'text': text, 'words': [{'x': x, 'y': y, 'width': 30, 'height': 30}]}


class Parse(unittest.TestCase):
    def test_score(self):
        self.assertEqual(parse_score([line('90/100')]), 90)
        self.assertEqual(parse_score([line('100/100.')]), 100)
        self.assertIsNone(parse_score([line('보상 정보')]))

    def test_rows(self):
        rows = parse_rows([line('매일매일 룬 다듬기 (0/1)', 60), line('소환사의 본분 (2/3)', 360),
                           line('우정 나누기 (0/5)', 550)])
        self.assertEqual(rows['summon']['done'], 2)
        self.assertEqual(rows['summon']['need'], 3)
        self.assertEqual(rows['friend']['need'], 5)
        self.assertNotIn('rune', rows)


class Screens(unittest.TestCase):
    def test_real_frames(self):
        v = ExtraVision('profiles')
        expected = {'dae-popup-summon': 'mission_popup', 'okjeol-popup-summon': 'mission_popup',
                    'dae-summon-list': 'summon', 'dae-summon-list-scrolled': 'summon',
                    'dae-summon-ready': 'summon_ready', 'okjeol-summon-ready': 'summon_ready',
                    'dae-summon-result': 'summon_result', 'okjeol-summon-result': 'summon_result',
                    'okjeol-friend-list': 'friend_list', 'okjeol-friend-dialog': 'friend_dialog',
                    'heeok-social-max': 'social_max',
                    'okjeol-friend-after': None, 'okjeol-summon-anim': None, 'dae-missions-rows': None,
                    'dae-village-main': None, 'dae-village-summon-field': None}
        for name, screen in expected.items():
            self.assertEqual(v.screen(img(name)), screen, name)

    def test_summon_needs_unknown_scroll_and_mana(self):
        import numpy as np
        v = ExtraVision('profiles')
        a = np.asarray(img('dae-summon-ready')).copy()
        a[40:150, 215:340] = a[40:150, 215:340][:, ::-1]        # another scroll in the preview box
        self.assertEqual(v.screen(Image.fromarray(a)), 'summon')
        a = np.asarray(img('dae-summon-ready')).copy()
        box = a[502:528, 136:166]
        box[(box[..., 2] > 150) & (box[..., 0] < 140)] = (225, 40, 130)   # crystal-coloured price icon
        self.assertEqual(v.screen(Image.fromarray(a)), 'summon')


class Store:
    def __init__(self):
        self.flags = {}

    def flag(self, wid, key, value=None):
        if value is None:
            return self.flags.get(key)
        self.flags[key] = value


class Device:
    def __init__(self, image):
        self.image = image
        self.taps = []
        self.drags = []

    def capture(self):
        return self.image

    def tap(self, xy):
        self.taps.append(tuple(xy))

    def drag(self, start, end, duration_ms=0):
        self.drags.append((tuple(start), tuple(end)))


def cycle(image, options=None):
    events = [threading.Event() for _ in range(3)]
    facility = {'dae-village-main': [720, 321]}
    w = SimpleNamespace(id='account1', store=Store(), paused=events[0], emergency=events[1], stop=events[2],
                        device=Device(image), expected=None, paused_reason=None)
    w.pause = lambda reason: setattr(w, 'paused_reason', reason)
    w.rec = SimpleNamespace(path=Path('profiles/account1.json'))
    c = SimpleNamespace(w=w, task={'enabled': True, 'started': time.time(), 'phase': 'collecting'},
                        options=options if options is not None else
                        {'enabled': True, 'summon_return': {'account1': ROUTE_DAE}},
                        last_input=-1e9, vision=MissionVision('profiles'))
    c.save = lambda: None
    c.facility = facility
    return c


class Flow(unittest.TestCase):
    def setUp(self):
        self.clock = [100.0]

    def run_step(self, c, x, name, answers=None):
        if answers is not None:
            x.read = lambda image, kind, box: answers.get(kind)
        c.w.device.image = img(name)
        self.clock[0] += 2.0
        c.current = name
        if x.t.get('extra'):
            return x.handle(c.w.device.image, self.clock[0])
        return x.plan(c.w.device.image, self.clock[0])

    def test_summon_and_return(self):
        c = cycle(img('dae-missions-rows'))
        x = MissionExtras(c)
        rows = [line('매일매일 룬 다듬기 (0/1)', 120), line('소환사의 본분 (2/3)', 357), line('우정 나누기 (0/5)', 549)]
        d = x.day()
        d['tried'] = ['friend', 'friend']                 # tried twice today already
        x.save_day(d)
        self.assertTrue(self.run_step(c, x, 'dae-missions-rows', {'score': [line('80/100')], 'rows': rows}))
        e = x.t['extra']
        self.assertEqual((e['step'], e['left']), ('summon', 1))
        tx, ty = c.w.device.taps[-1]                              # 소환사의 본분 바로가기 (row y 345-400)
        self.assertEqual(tx, 872)
        self.assertTrue(345 < ty < 400, ty)
        self.run_step(c, x, 'dae-popup-summon')
        self.assertEqual(x.t['last_action'], 'extra_popup_go')
        self.run_step(c, x, 'dae-summon-list', {'summon_list': [line('바람의 소환서(3~5성)', 300)]})
        self.assertEqual(x.t['last_action'], 'extra_summon_list_up')    # unknown scroll not visible yet
        self.run_step(c, x, 'dae-summon-list-scrolled',
                      {'summon_list': [line('바람의 소환서(3~5성)', 300), line('미지의 소환서(1~3성)', 590),
                                       line('신비의 소환서(3~5성)', 870)]})
        self.assertEqual(x.t['last_action'], 'extra_select_unknown')
        self.run_step(c, x, 'dae-summon-ready')
        self.assertEqual(x.t['last_action'], 'extra_summon')
        self.assertEqual(c.w.device.taps[-1], (172, 498))
        self.run_step(c, x, 'okjeol-summon-anim')
        self.run_step(c, x, 'dae-summon-result')
        self.assertEqual(x.t['last_action'], 'extra_summon_ok')
        self.run_step(c, x, 'dae-summon-ready')
        self.assertEqual(x.t['last_action'], 'extra_summon_close')       # 1 summon was enough
        # Village: the recorded drags, then the facility is recognised again.
        c.w.rec.recognize = lambda image: SimpleNamespace(
            state='dungeon_home', facts={'menu': 'basic', 'facility_button': c.facility.get(c.current)})
        for name in ('dae-village-summon-field', 'dae-village-return1', 'dae-village-return2'):
            self.run_step(c, x, name)
        self.assertEqual(len(c.w.device.drags), 1 + 3)                  # list drag + village route
        self.assertIsNone(self.run_step(c, x, 'dae-village-main'))
        self.assertNotIn('extra', x.t)
        self.assertEqual(x.t['phase'], 'route')
        self.assertIsNone(c.w.paused_reason)
        for tx, ty in c.w.device.taps:
            self.assertFalse(tx < 120 and 100 < ty < 200, (tx, ty))      # the left '상점' icon is never touched

    def test_return_not_found_pauses(self):
        c = cycle(img('dae-village-summon-field'))
        x = MissionExtras(c)
        x.t['extra'] = {'step': 'summon', 'sub': 'return', 'left': 1, 'summons': 1, 'started': time.time(), 'drags': 0}
        c.w.rec.recognize = lambda image: SimpleNamespace(state='dungeon_home', facts={'menu': 'basic'})
        for _ in range(8):
            self.run_step(c, x, 'dae-village-summon-field')
        self.assertEqual(c.w.paused_reason, 'daily_summon_return_unverified')

    def test_friend(self):
        c = cycle(img('dae-missions-rows'))
        x = MissionExtras(c)
        rows = [line('소환사의 본분 (2/3)', 357), line('우정 나누기 (0/5)', 549)]
        self.run_step(c, x, 'dae-missions-rows', {'score': [line('75/100')], 'rows': rows})
        self.assertEqual(x.t['extra']['step'], 'friend')
        self.run_step(c, x, 'okjeol-popup-summon')
        self.run_step(c, x, 'okjeol-friend-list')
        self.assertEqual(x.t['last_action'], 'extra_send_all')
        self.run_step(c, x, 'okjeol-friend-dialog')
        self.assertEqual(x.t['last_action'], 'extra_friend_ok')
        self.run_step(c, x, 'okjeol-friend-after')
        self.run_step(c, x, 'okjeol-friend-list')
        self.assertEqual(x.t['last_action'], 'extra_community_close')
        self.assertIsNone(self.run_step(c, x, 'dae-village-main'))
        self.assertNotIn('extra', x.t)

    def test_friend_social_points_full(self):
        """12-16 22:0x 희옥 (3000 hearts): '소셜 포인트 최대 보유량 … 계속 진행하시겠습니까?' -> 예, not abandoned."""
        c = cycle(img('dae-missions-rows'))
        x = MissionExtras(c)
        self.run_step(c, x, 'dae-missions-rows', {'score': [line('35/100')], 'rows': [line('우정 나누기 (0/5)', 549)]})
        self.run_step(c, x, 'okjeol-popup-summon')
        self.run_step(c, x, 'okjeol-friend-list')
        self.assertEqual(x.t['last_action'], 'extra_send_all')
        for _ in range(6):                               # 12 s on the popup: still handled, never abandoned
            self.assertTrue(self.run_step(c, x, 'heeok-social-max'))
        self.assertEqual(x.t['last_action'], 'extra_social_max_yes')
        self.assertIn('extra', x.t)
        self.run_step(c, x, 'okjeol-friend-list')
        self.run_step(c, x, 'okjeol-friend-list')               # 2.5 s after the last tap
        self.assertEqual(x.t['last_action'], 'extra_community_close')
        self.assertIsNone(self.run_step(c, x, 'dae-village-main'))
        self.assertNotIn('extra', x.t)

    def test_score_100_completes_the_day(self):
        c = cycle(img('okjeol-missions-100'))
        x = MissionExtras(c)
        self.assertFalse(self.run_step(c, x, 'okjeol-missions-100', {'score': [line('100/100.')]}))
        self.assertTrue(x.complete_today())

    def test_no_route_skips_summon(self):
        c = cycle(img('okjeol-missions-90'), {'enabled': True, 'summon_return': {}})
        x = MissionExtras(c)
        rows = [line('소환사의 본분 (2/3)', 357)]
        self.assertTrue(self.run_step(c, x, 'okjeol-missions-90', {'score': [line('90/100')], 'rows': rows}))
        self.assertEqual(x.t['last_action'], 'extra_list_up')          # friend row searched below (3 drags)
        self.assertTrue(self.run_step(c, x, 'okjeol-missions-90'))
        self.assertTrue(self.run_step(c, x, 'okjeol-missions-90'))
        self.assertFalse(self.run_step(c, x, 'okjeol-missions-90'))
        self.assertEqual(c.w.device.taps, [])
        self.assertNotIn('extra', x.t)

    def test_route_per_game_account(self):
        routes = {'account1': ROUTE_DAE, 'account1#hunik': ROUTE_DAE[:1]}
        c = cycle(img('okjeol-missions-90'), {'enabled': True, 'summon_return': routes})
        x = MissionExtras(c)
        self.assertEqual(x.return_drags(), ROUTE_DAE)
        c.w.account = {'identity': 'hunik'}
        self.assertEqual(x.return_drags(), ROUTE_DAE[:1])
        c.w.account = {'identity': 'other'}
        self.assertEqual(x.return_drags(), [])                         # never another village's route

    def test_disabled(self):
        c = cycle(img('okjeol-missions-90'), {'enabled': True, 'complete_to_100': False})
        self.assertFalse(MissionExtras(c).plan(img('okjeol-missions-90'), 100.0))


if __name__ == '__main__':
    unittest.main()
