"""Scheduled interactive-user entry point; never clears an explicit stop."""
import argparse,logging,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def manager_running(cfg):
    from swmanager.lock import ProcessLock
    try:
        with ProcessLock(Path(cfg['data_dir'])/'manager.lock'):pass
    except ValueError:return True
    return False

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--now',action='store_true');parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    from swmanager.app import load_config
    from swmanager.daily_startup import load_settings,due
    cfg=load_config(ROOT/'manager-config.json');settings=load_settings(cfg)
    if args.check:
        from swmanager.mumu_launcher import MuMuLauncher
        launcher=MuMuLauncher(cfg,settings)
        for a in cfg['accounts']:
            if a['id'] in settings['accounts']:print(a.get('summoner_name',a['id']),launcher.binding(a),'바인딩 확인')
        print('예약 활성:',settings['enabled'],'매일',settings['start_time'],'긴급정지 자동 해제 없음');return 0
    if not settings.get('enabled') or not args.now and not due(settings):return 0
    if manager_running(cfg) or (Path(cfg['data_dir'])/'RESTART_HOLD').exists():
        print('기존 관리자 또는 재기동 보류 유지 · 중복 시작 생략');return 0
    # Use the ordinary entry point, preserving all existing migration/locks.
    import os
    os.chdir(ROOT)
    if args.now:
        # Manager owns startup input. A one-time flag requests preparation only,
        # including the normal per-account pause and unresolved-operation gates.
        os.environ['SUMMONERS_PREPARE_NOW']='1'
    sys.argv=['rta_local','gui']
    try:
        # 2026-11-28 design 31: start the wa_audit background audit with the manager (single instance, read-only).
        import subprocess
        pyw=ROOT/'.venv'/'Scripts'/'pythonw.exe'
        if pyw.exists():
            subprocess.Popen([str(pyw),'-X','utf8','-m','wa_audit.watch'],cwd=str(ROOT),
                             creationflags=getattr(subprocess,'DETACHED_PROCESS',0)|getattr(subprocess,'CREATE_NO_WINDOW',0))
    except Exception:
        logging.exception('wa_audit watch start failed')
    try:
        from rta_local.__main__ import main as gui_main
        gui_main()
    except ValueError as exc:
        if '이미 실행 중인 관리자' in str(exc):
            print('기존 관리자 유지 · 중복 시작 생략');return 0
        logging.exception('Daily startup failed');return 1
    return 0

if __name__=='__main__':raise SystemExit(main())
