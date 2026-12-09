"""2026-12-02 user: '월드보스 쓰러짐 문구 뜰텐데 예외처리도 좀 해놔' (design 20, 12-02 절)."""
import unittest

from swmanager import world_boss as wb


class DefeatedNotice(unittest.TestCase):
    def test_reads_notice_and_button(self):
        lines = [{'text': '월드 보스가 쓰러졌습니다.', 'words': []},
                 {'text': '확인', 'words': [{'text': '확인', 'x': 330, 'y': 240, 'width': 40, 'height': 20}]}]
        hit = wb.defeated_notice_of(lines)
        self.assertEqual(hit['point'], [500, 340])
        self.assertIsNone(hit['seconds'])

    def test_time_in_notice(self):
        hit = wb.defeated_notice_of([{'text': '월드 보스가 처치되었습니다 (남은시간 01:02:03)', 'words': []}])
        self.assertEqual(hit['seconds'], 3723)
        self.assertEqual(hit['point'], [500, 339])

    def test_other_text_ignored(self):
        self.assertIsNone(wb.defeated_notice_of([{'text': '월드 보스 전투 결과 정산 중', 'words': []}]))
        self.assertIsNone(wb.defeated_notice_of([{'text': '몬스터가 쓰러졌습니다', 'words': []}]))
        self.assertIsNone(wb.defeated_notice_of([]))

    def test_texts(self):
        self.assertIn('쓰러짐', wb.unavailable_text({'reason': 'defeated', 'at': wb.next_reset()}))
        self.assertIn('00:10', wb.clock(wb.next_reset()))


if __name__ == '__main__':
    unittest.main()
