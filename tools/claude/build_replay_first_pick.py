"""Top players' FIRST pick per monster (design 28/33 2026-12-01; rewritten design 34 §7.16, 2026-12-03 23:4x).

The 12-01 version read data-runtime/replay-drafts.jsonl and counted ban-screen slot 0 of BOTH teams as a first pick.
Only the left team picks first (design 34 §7.13 A1, 78/78); the right team's slot 0 is its reply to that opener
(물차우 52 / 풍소니아 49 'first picks' there, 0 / 1 of 3,132 true openers). The table now comes from the pick order of
the ML replays (first picker's pick 1 only) and is rebuilt every learning cycle by tools/ml/response_pick.py --cycle.
Old version: build_replay_first_pick.py.bak-20261203-2345.
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/build_replay_first_pick.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools' / 'ml'))
import response_pick  # noqa: E402

response_pick.write_first_pick(response_pick.load())
