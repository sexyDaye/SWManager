"""Korean monster name <-> catalog English name by sound (2026-11-25).

Collab twins share base stats and skills but not names: 예니퍼 = Yennefer / 타르니샤 = Tarnisha,
바이슨 = M. BISON / 카르날 = Karnal, 바예크 = Bayek / 아슈르 = Ashour … The in-game Korean name is
romanised (revised romanisation, simplified) and compared with each candidate's English name.
"""
import difflib
import re

CHO = ['g', 'kk', 'n', 'd', 'tt', 'r', 'm', 'b', 'pp', 's', 'ss', '', 'j', 'jj', 'ch', 'k', 't', 'p', 'h']
JUNG = ['a', 'ae', 'ya', 'yae', 'eo', 'e', 'yeo', 'ye', 'o', 'wa', 'wae', 'oe', 'yo', 'u', 'wo', 'we', 'wi',
        'yu', 'eu', 'ui', 'i']
JONG = ['', 'k', 'k', 'k', 'n', 'n', 'n', 't', 'l', 'k', 'm', 'l', 'l', 'l', 'p', 'l', 'm', 'p', 'p', 't', 't',
        'ng', 't', 't', 'k', 't', 'p', 't']


def romanize(text):
    out = []
    for ch in text or '':
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            out.append(CHO[code // 588] + JUNG[(code % 588) // 28] + JONG[code % 28])
        elif ch.isalnum():
            out.append(ch.lower())
    return ''.join(out)


def _norm_en(name):
    return re.sub(r'[^a-z0-9]', '', (name or '').lower())


def sound_score(ko, en):
    """0..1 similarity of a Korean name's romanisation with an English name (loose vowels); Japanese
    names are written family name first in Korean (카자마 진 = Jin Kazama), so both orders count."""
    words = (en or '').split()
    if len(words) > 1:
        return max(_score(ko, en), _score(ko, ' '.join(reversed(words))))
    return _score(ko, en)


def _score(ko, en):
    a = romanize(ko)
    b = _norm_en(en)
    if not a or not b:
        return 0.0
    loose = lambda s: re.sub(r'[aeiouyw]+', 'a', s.replace('eu', '').replace('f', 'p').replace('v', 'b')
                             .replace('l', 'r').replace('sh', 's').replace('ch', 's'))
    return max(difflib.SequenceMatcher(None, a, b).ratio(), difflib.SequenceMatcher(None, loose(a), loose(b)).ratio())


def best_by_sound(ko, candidates):
    """candidates: [(key, english_name)] -> key whose English name sounds most like `ko`, or None
    when it is not clearly better than the runner-up."""
    scored = sorted(((sound_score(ko, en), key) for key, en in candidates), reverse=True)
    if not scored:
        return None
    if len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08:
        return scored[0][1]
    return None
