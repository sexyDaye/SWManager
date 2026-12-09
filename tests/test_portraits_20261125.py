"""Design 25 §16 (2026-11-25 user: 형상변환 고려 상대 초상 인식): every monster's official icon identifies
our pool portraits (real game tiles) — no wrong id, elemental near-ties held back or settled by hue."""
import json
import unittest
from pathlib import Path

from PIL import Image

from rta_local import portraits

ROOT = Path(__file__).resolve().parents[1]


class Portraits(unittest.TestCase):
    def test_pool_portraits_identified_without_wrong_ids(self):
        prof = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['portraits']
        ok, wrong = 0, []
        for cid, path in prof.items():
            got = portraits.identify(Image.open(ROOT / path))
            ok += got == cid
            if got not in (cid, None):
                wrong.append((cid, got))
        self.assertEqual(wrong, [])
        self.assertGreaterEqual(ok, 36)

    def test_skin_key_returns_base_id(self):
        rows = [d for d in portraits.database() if '@' in d['key']]
        for d in rows:
            self.assertEqual(d['cid'], d['key'].split('@')[0])


if __name__ == '__main__':
    unittest.main()
