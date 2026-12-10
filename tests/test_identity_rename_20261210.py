"""2026-12-10 22:1x user: "훈익 << 계정 닉네임을 칸다소바로 바꿨어 뭐수정할거있으면 미리 수정해둬요".

The village name picture of 훈익 no longer matched (21:55 best 0.41) and village actions went on with unverified
records after 5 unreadable reads. The slot's game account without a name picture is now learned from a verified
village plate that shows none of the known names (design 36 '닉네임 변경'). The old name stays a command alias.
The old '훈익' plate frame (evidence h7) stands in for the renamed plate: it is 'a name with no picture'.
"""
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from swmanager import game_identity
from swmanager import identity_rotation as rot

ROOT = Path(__file__).resolve().parents[1]
RENAMED = ROOT / 'evidence/account3-hunik-roster-20261209/h7.png'      # village, plate with a name not on file
HEEOK = ROOT / 'data-runtime/screens/5dc1d9fd00d14455a60e4bca148618cc/2b1cb1277e944f2cb596bb92b8cf2f7e.png'
BOX = ROOT / 'evidence/account3-hunik-roster-20261209/h6.png'          # monster box: no name plate
ACCOUNT = {'id': 'account3', 'summoner_name': '희옥', 'hive_id': 'Wenycurebe',
           'identities': {'hunik': {'summoner_name': '칸다소바', 'aliases': ['훈익'], 'hive_id': 'kkang0049'}}}


def names_dir(d):
    p = Path(d) / 'profiles/templates/identity'
    p.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / 'profiles/templates/identity/account3-default.png', p / 'account3-default.png')
    return p


@unittest.skipUnless(RENAMED.is_file() and HEEOK.is_file() and BOX.is_file(), 'local evidence frames')
class LearnRenamedName(unittest.TestCase):
    def worker(self, d, identity, image):
        acc = dict(ACCOUNT)
        if identity:
            acc.update(identity=identity, summoner_name='칸다소바', default_summoner_name='희옥')
        self.paused = []
        return SimpleNamespace(id='account3', account=acc, streak=2, operation=None,
                               cfg={'data_dir': str(d), '_config_path': str(Path(d) / 'manager-config.json')},
                               last_image=Image.open(image), store=SimpleNamespace(unresolved=lambda a: []),
                               pause=self.paused.append, challenge=SimpleNamespace(manager=None))

    home = SimpleNamespace(state='dungeon_home')

    def test_plate_check(self):
        self.assertTrue(game_identity.plate_visible(Image.open(RENAMED)))
        self.assertTrue(game_identity.plate_visible(Image.open(HEEOK)))
        self.assertFalse(game_identity.plate_visible(Image.open(BOX)))

    def test_records_of_the_renamed_account_learn_then_confirm(self):
        with tempfile.TemporaryDirectory() as d:
            pic = names_dir(d) / 'account3-hunik.png'
            w = self.worker(d, 'hunik', RENAMED)
            self.assertTrue(game_identity.watch(w, self.home, 0))      # 1st read: candidate, village held
            self.assertFalse(pic.exists())
            self.assertTrue(game_identity.watch(w, self.home, 3))      # 2nd equal read: learned
            self.assertTrue(pic.exists())
            self.assertFalse(game_identity.watch(w, self.home, 4))     # the new picture confirms the records
            self.assertEqual(self.paused, [])
            self.assertEqual(game_identity.read_name(Image.open(RENAMED), game_identity.name_templates(
                w.cfg, w.account))[0], 'hunik')
            self.assertEqual(game_identity.read_name(Image.open(HEEOK), game_identity.name_templates(
                w.cfg, w.account))[0], 'default')

    def test_renamed_account_on_heeok_records_switches(self):
        with tempfile.TemporaryDirectory() as d:
            names_dir(d)
            w = self.worker(d, None, RENAMED)
            for t in (0, 3, 4):
                self.assertTrue(game_identity.watch(w, self.home, t))  # learn (2 reads), then 1st read as hunik
            self.assertTrue(game_identity.watch(w, self.home, 25))     # 2nd read -> switch to hunik
            self.assertEqual(self.paused, ['game_identity_switch'])
            self.assertEqual(game_identity.selected(d), {'account3': 'hunik'})

    def test_known_name_or_no_plate_learns_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            pic = names_dir(d) / 'account3-hunik.png'
            w = self.worker(d, None, HEEOK)
            for t in (0, 3, 30):
                self.assertFalse(game_identity.watch(w, self.home, t))
            w = self.worker(d, None, BOX)
            for t in (0, 4, 8, 12, 16, 20):
                game_identity.watch(w, self.home, t)
            self.assertFalse(pic.exists())
            self.assertEqual(self.paused, [])

    def test_two_missing_pictures_learn_nothing(self):
        acc = dict(ACCOUNT, identities={'hunik': {}, 'other': {}})
        self.assertIsNone(game_identity.missing_key(acc, {'default': object()}))
        self.assertEqual(game_identity.missing_key(ACCOUNT, {'default': object()}), 'hunik')


@unittest.skipUnless(RENAMED.is_file(), 'local evidence frames')
class SwitchFromRenamed(unittest.TestCase):
    def test_profile_tap_while_the_renamed_current_account_is_shown(self):
        with tempfile.TemporaryDirectory() as d:
            names_dir(d)
            cfg = {'_config_path': str(Path(d) / 'manager-config.json')}
            templates = game_identity.name_templates(cfg, ACCOUNT)
            self.assertEqual(sorted(templates), ['default'])
            w = SimpleNamespace(id='account3', account=dict(ACCOUNT, identity='hunik'))
            with patch('swmanager.startup_login.screen', return_value={'state': 'dungeon_home'}):
                to_heeok = rot.reader(w, ('희옥', 'Wenycurebe'), 'hunik', templates, ocr=lambda im: [])
                f = to_heeok(Image.open(RENAMED))
            self.assertEqual(f['startup_action'], 'identity_profile')


class Alias(unittest.TestCase):
    def test_old_nickname_still_names_the_account(self):
        self.assertEqual(rot.key_by_name(ACCOUNT, '훈익'), 'hunik')
        self.assertEqual(rot.key_by_name(ACCOUNT, '칸다소바'), 'hunik')
        self.assertEqual(rot.key_by_name(ACCOUNT, '희옥'), 'default')
        self.assertEqual(rot.target_of(ACCOUNT, 'hunik'), ('칸다소바', 'kkang0049'))

    def test_alias_is_not_copied_onto_the_account(self):
        self.assertIn('aliases', game_identity.META)


if __name__ == '__main__':
    unittest.main()
