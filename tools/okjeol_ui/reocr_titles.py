"""Re-read skill titles the OCR missed (design 24 ③), from the saved tooltip crops.

Short titles ('맹습') are sometimes skipped by Windows OCR, so the first line read was the
description and it was stored as the name. The crop is fine: the title sits in the top band above
the divider. Read only that band at several scales; when found, the wrong 'name' goes back to the
front of the description. Rows are rewritten in place (a .bak copy is kept).
Usage: reocr_titles.py Fire Water ...
"""
import json
import re
import shutil
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_skills import OUT_DIR, bad_name, ocr_lines  # noqa: E402


def band_title(img):
    band = img.crop((0, 0, img.width, min(img.height, 95)))
    for scale in (0.5, 0.7, 1.0, 0.35):
        b = band.resize((max(1, int(band.width * scale)), max(1, int(band.height * scale))))
        pad = Image.new('RGB', (b.width + 60, b.height + 60), (30, 22, 18))
        pad.paste(b, (30, 30))
        got = ' '.join(l['text'].strip() for l in ocr_lines(pad)).strip()
        if got and re.search(r'[가-힣]', got) and not bad_name(got):
            return got
    return None


def fix(element):
    path = OUT_DIR / ('%s.jsonl' % element)
    rows = [json.loads(l) for l in path.read_text(encoding='utf8').splitlines()]
    fixed = 0
    for r in rows:
        stem = '%s-%s%s' % (r['element'], re.sub(r'\W', '', r['name_ko']) or 'x',
                            '-f%d' % r['form'] if r.get('form') else '')
        for i, s in enumerate(r['skills']):
            if not bad_name(s['name']):
                continue
            img = OUT_DIR / ('%s-%d.jpg' % (stem, i))
            if not img.exists():
                continue
            name = band_title(Image.open(img).convert('RGB'))
            if name:
                if s['name'].strip() and not s['name'].startswith('Lv'):
                    s['text'] = (s['name'] + ' ' + s['text']).strip()
                s['name'] = name
                s['retitled'] = True
                fixed += 1
    shutil.copy(path, path.with_suffix('.jsonl.bak'))
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf8')
    return fixed


if __name__ == '__main__':
    for el in sys.argv[1:]:
        print(el, 'retitled', fix(el))
