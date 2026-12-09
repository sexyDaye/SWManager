#!/bin/sh
# 2026-11-27: World Arena maintenance poller for 옥절. Every 15 min queue world_arena; the entry ends the
# request cleanly while '점검 중' (design 09 17:11). Exits when the chooser leads into World Arena (rta_choose_world).
cd "$(dirname "$0")/../.."
end=$(( $(date +%s) + 4*3600 ))
while [ "$(date +%s)" -lt "$end" ]; do
  mark=$(wc -l < data-runtime/runtime.log)
  .venv/Scripts/python.exe -X utf8 tools/claude/queue_command.py account2 world_arena >/dev/null 2>&1
  sleep 70
  new=$(tail -n +"$mark" data-runtime/runtime.log | grep -E "account2 (RTA entry action=rta_choose_world|World Arena under maintenance|paused: )")
  if echo "$new" | grep -q "rta_choose_world"; then echo "WA_OPEN $(date +%H:%M)"; exit 0; fi
  if echo "$new" | grep -q "paused: "; then echo "PAUSED $(date +%H:%M): $(echo "$new" | grep 'paused: ' | tail -1 | cut -c1-120)"; exit 2; fi
  sleep 830
done
echo "TIMEOUT $(date +%H:%M)"; exit 1
