"""Relaunch the manager after it closed itself for a game-account switch (design 36, 2026-12-09).

Started detached by swmanager.game_identity.relaunch. Waits for the old manager process to exit (at most
WAIT seconds; if it never exits nothing is relaunched), removes the old process's helper windows that a dashboard
close leaves behind (wa_threat_overlay, wa_audit.watch; run-manager.bat starts them again), then starts
run-manager.vbs through explorer.exe as the user's restart procedure does.
"""
import argparse
import ctypes
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGFILE = ROOT / 'data-runtime' / 'relaunch.log'
WAIT = 300


def log(text):
    with LOGFILE.open('a', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + text + '\n')


def wait_exit(pid):
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x00100000, False, pid)   # SYNCHRONIZE
    if not handle:
        return True
    try:
        return kernel.WaitForSingleObject(handle, WAIT * 1000) == 0
    finally:
        kernel.CloseHandle(handle)


def kill_helpers():
    script = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and "
              "($_.CommandLine -like '*wa_threat_overlay*' -or $_.CommandLine -like '*wa_audit.watch*') } | "
              "ForEach-Object { taskkill /T /F /PID $_.ProcessId | Out-Null }")
    subprocess.run(['powershell', '-NoProfile', '-Command', script], capture_output=True, timeout=60,
                   creationflags=0x08000000)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pid', type=int, required=True)
    args = parser.parse_args()
    log(f'relaunch requested; waiting for manager pid {args.pid}')
    if not wait_exit(args.pid):
        log('manager did not exit; nothing relaunched')
        return
    time.sleep(3)
    try:
        kill_helpers()
    except Exception as exc:
        log(f'helper cleanup failed: {exc!r}')
    subprocess.Popen(['explorer.exe', str(ROOT / 'run-manager.vbs')])
    log('run-manager.vbs started')


if __name__ == '__main__':
    main()
