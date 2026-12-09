"""2026-11-30 18:35: a 옥절 match whose battle names include a monster the opponent did not draft (complete ban-screen
record) is not learned from. Real logs: 454839bb (Karl named, not drafted) and a clean match."""
import json
import unittest
from pathlib import Path

from rta_local import match_review as MR

ROOT = Path(__file__).resolve().parents[1]


def log(prefix):
    p = next((ROOT / 'data-runtime/wa-matchlog').glob(prefix + '*.jsonl'), None)
    return p


class MisnamedSkip(unittest.TestCase):
    def test_karl_match_is_flagged(self):
        p = log('454839bb')
        if p is None:
            self.skipTest('log not present')
        lines = MR.load_lines(p)
        wrong = MR.misnamed_enemies(lines, MR.draft_of(p.stem))
        self.assertEqual([c for c, _ in wrong], ['20015'])

    def test_incomplete_ban_record_flags_nothing(self):
        draft = {'ban': {'chosen_id': '1', 'slots': [{'id': '1'}, {'id': '2'}, {'id': '3'}, {'id': '4'}]}}
        lines = [{'enemies': [{'cid': '99991'}, {'cid': '2'}]}]
        self.assertEqual(MR.misnamed_enemies(lines, draft), [])

    def test_small_share_is_tolerated(self):
        draft = {'ban': {'chosen_id': '5', 'slots': [{'id': c} for c in ('11', '21', '31', '41', '5')]}}
        lines = [{'enemies': [{'cid': '11'}, {'cid': '21'}, {'cid': '31'}, {'cid': '41'}]}] * 12
        lines = lines + [{'enemies': [{'cid': '99991'}]}]
        self.assertEqual(MR.misnamed_enemies(lines, draft), [])


if __name__ == '__main__':
    unittest.main()
