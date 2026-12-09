"""Convert the raw Lucksack capture into data-reference/lucksack-s39/stats.json.

Raw capture (browser, see docs/world-arena-improvement.md):
  {summary:{id:{battle_count,pick_count,win_rate,pick_rate,ban_rate,lead_rate,...}},
   against:{id:[[other_id,name,played_with,winrate_with,played_against,winrate_against],...]},
   with:{id:[...same rows ordered by played_with...]}}
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(raw):
    out = {'source': raw.get('source'), 'fetched': raw.get('fetched'), 'owned': raw.get('owned'),
           'summary': {}, 'against': {}, 'with': {}, 'names': {}}
    for mid, s in (raw.get('summary') or {}).items():
        if not s or not s.get('pick_count'):
            continue
        out['summary'][mid] = {'win_rate': round(s['win_rate'], 4), 'pick_rate': round(s['pick_rate'], 4),
                               'ban_rate': round(s['ban_rate'], 4), 'lead_rate': round(s['lead_rate'], 4),
                               'picks': s['pick_count'], 'battles': s['battle_count']}
    out['names'].update({str(k): v for k, v in (raw.get('names') or {}).items()})
    for kind in ('against', 'with'):
        for mid, rows in (raw.get(kind) or {}).items():
            for other, name, pw, ww, pa, wa in rows or []:
                if name:
                    out['names'][str(other)] = name
                if pa and wa is not None and pa >= 100:
                    out['against'].setdefault(mid, {})[str(other)] = [pa, round(wa, 4)]
                if pw and ww is not None and pw >= 100:
                    out['with'].setdefault(mid, {})[str(other)] = [pw, round(ww, 4)]
    return out


def parse_packed(text, fetched=None, source=None):
    """Packed capture (packed.txt): rates in per-mille, game counts divided by 10.

    S|id:picks/10:win:pick:ban:lead;...   A|id=other:games/10:win,...;...   W|same for partners
    """
    raw = {'source': source or 'https://api.lucksack.gg season 39, rank group 102 = Guardian (All)',
           'fetched': fetched, 'summary': {}, 'against': {}, 'with': {}}
    for line in text.strip().splitlines():
        kind, body = line.split('|', 1)
        for item in filter(None, body.split(';')):
            if kind == 'S':
                mid, picks, win, pick, ban, lead = item.split(':')
                raw['summary'][mid] = {'pick_count': int(picks) * 10, 'battle_count': None,
                                       'win_rate': int(win) / 1000, 'pick_rate': int(pick) / 1000,
                                       'ban_rate': int(ban) / 1000, 'lead_rate': int(lead) / 1000}
                continue
            mid, rows = item.split('=', 1)
            out = []
            for row in filter(None, rows.split(',')):   # 'id=' = no rows above the game floor
                other, games, win = row.split(':')
                games, win = int(games) * 10, int(win) / 1000
                out.append([other, '', games, win, 0, None] if kind == 'W' else [other, '', 0, None, games, win])
            raw['with' if kind == 'W' else 'against'][mid] = out
    return raw


# 2026-11-24 (account2 '심판자 3' plan, docs/design/23-okjeol-ok3.md): a second capture,
# season 39 rank group 103 = Punisher 2+3, lives in data-reference/lucksack-s39-p23/ with a
# names.json next to packed.txt. Its source label and fetch time are read from meta.json.
if __name__ == '__main__':
    src = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / 'data-reference/lucksack-s39/raw.json')
    dst = Path(sys.argv[2] if len(sys.argv) > 2 else ROOT / 'data-reference/lucksack-s39/stats.json')
    text = src.read_text(encoding='utf-8')
    info = json.loads((src.parent / 'meta.json').read_text(encoding='utf-8')) if (src.parent / 'meta.json').exists() else {}
    raw = (parse_packed(text, info.get('fetched', '2026-11-09T07:49:27Z'), info.get('source'))
           if src.suffix == '.txt' else json.loads(text))
    if (src.parent / 'names.json').exists():
        raw['names'] = json.loads((src.parent / 'names.json').read_text(encoding='utf-8')).get('names', {})
    data = build(raw)
    dst.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(dst, 'summary', len(data['summary']), 'against', sum(map(len, data['against'].values())),
          'with', sum(map(len, data['with'].values())))
