import argparse,json,logging,time
from pathlib import Path
from swmanager.lock import ProcessLock
from swmanager.store import Store
from .runner import LocalManager

def _start_overlays(root, config, manager):
    """2026-11-26 user: "관리자 재기동할때마다 자동으로 파워밸런스 계정별로 나오게해야지".
    One click-through threat/power overlay (tools/wa_threat_overlay.py) per enabled account, detached,
    never twice. Failure only logs: the manager itself must start regardless."""
    import logging, subprocess, sys as _sys
    try:
        import ctypes  # noqa: F401
        out = subprocess.run(['powershell', '-NoProfile', '-Command',
                              "Get-CimInstance Win32_Process -Filter \"name='python.exe' or name='pythonw.exe'\" | "
                              "Where-Object { $_.CommandLine -match 'wa_threat_overlay' } | "
                              "ForEach-Object { [string]$_.ProcessId + ' ' + $_.CommandLine }"],
                             capture_output=True, encoding='utf-8', errors='replace', timeout=20).stdout or ''
    except Exception:
        out = ''
    # 2026-11-30 17:30: an overlay that is running but frozen (no heartbeat for 30 s) is replaced, not kept forever.
    import time as _time
    for worker in getattr(manager, 'workers', ()):
        acc = worker.id
        beat = root / 'data-runtime' / ('overlay-%s.alive' % acc)
        try:
            fresh = _time.time() - beat.stat().st_mtime < 30
        except OSError:
            fresh = False
        lines = [l for l in out.splitlines() if l.strip().endswith(acc)]
        if lines and not fresh:
            for l in lines:
                try:
                    subprocess.run(['taskkill', '/PID', l.split()[0], '/T', '/F'], capture_output=True, timeout=10)
                except Exception:
                    pass
            logging.getLogger('rta_local').warning('%s overlay had no heartbeat; restarting it', acc)
            out = chr(10).join(x for x in out.splitlines() if x not in lines)
    py = Path(_sys.executable)
    pyw = py.with_name('pythonw.exe')
    for worker in getattr(manager, 'workers', ()):
        acc = worker.id
        if any(l.strip().endswith(acc) for l in out.splitlines()):
            continue
        try:
            subprocess.Popen([str(pyw if pyw.exists() else py), '-X', 'utf8', str(root / 'tools' / 'wa_threat_overlay.py'), acc],
                             cwd=str(root), creationflags=0x00000008 | 0x00000200 | 0x08000000,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            logging.getLogger('rta_local').info('%s threat/power overlay started', acc)
        except Exception:
            logging.getLogger('rta_local').exception('%s overlay start failed', acc)


def main():
    parser=argparse.ArgumentParser(description='MuMu local RTA 1.12.12: per-device input, no desktop mouse')
    parser.add_argument('--config',default='rta-config.json')
    commands=parser.add_subparsers(dest='command',required=True)
    start=commands.add_parser('start');start.add_argument('--accounts',nargs='+',choices=['account1','account2'],default=['account1','account2'])
    start.add_argument('--matches',type=int,choices=range(1,31),default=30)
    commands.add_parser('stop');commands.add_parser('resume');commands.add_parser('status');commands.add_parser('check')
    gui_command=commands.add_parser('gui')
    gui_command.add_argument('--resume-rta-intents',nargs='+',choices=['account1','account2'],default=[])
    gui_command.add_argument('--start-rta-batch',nargs='+',choices=['account1','account2'],default=[])
    gui_command.add_argument('--resume-paused-rta',nargs='+',choices=['account1','account2'],default=[])
    args=parser.parse_args();path=Path(args.config).resolve();root=path.parent
    config=json.loads(path.read_text(encoding='utf8'));data=root/'data-runtime';data.mkdir(exist_ok=True)
    if args.command=='gui':(data/'RESTART_HOLD').unlink(missing_ok=True)   # a held restart has happened
    if args.command=='stop':(data/'STOP').write_text('Explicit local stop\n',encoding='utf8');return
    if args.command=='status':
        for p in data.glob('status-account*.json'):print(p.read_text(encoding='utf8'))
        return
    if args.command=='check':
        # Static files only: no game capture, connections or input.
        manager=LocalManager(root,config)
        from .device import MuMuDevice
        for account in config['accounts']:
            device=MuMuDevice(config['adb_executable'],account['vm_config'],account['serial'],manager.stop)
            device.check_binding()
            profile=json.loads((root/account['world_arena_profile']).read_text(encoding='utf8'))
            for name in ['catalog','arrow_reference','draft_reference']:
                if not (root/profile[name]).is_file():raise ValueError('Missing '+name)
            print(account['id'],account['serial'],'profile',len(profile['favorites']),'static checks OK')
        return
    if args.command=='gui':
        from swmanager.app import Manager,load_config,gui
        from tools.migrate_manager import finalize_migration
        with ProcessLock(config['legacy_manager_lock']),ProcessLock(data/'migration.lock'):
            # Take the runtime lock during final copy, release it before Manager acquires it.
            with ProcessLock(data/'manager.lock'):finalize_migration()
            manager=Manager(load_config(root/'manager-config.json'))
            # Deployment may re-submit the user's existing request, but never
            # clear a saved user pause/F8 stop or reset its match counter.
            for worker in manager.workers:
                explicit = worker.id in args.start_rta_batch
                if not explicit and worker.id not in args.resume_rta_intents and worker.id not in args.resume_paused_rta:
                    continue
                if (data/'STOP').exists() or manager.emergency.is_set():
                    logging.getLogger('rta_local').warning('%s global stop retained; no match request',worker.id)
                    continue
                saved_pause = worker.store.flag(worker.id,'manual_pause')
                if saved_pause:
                    if (saved_pause == 'user_pause' and worker.id in args.resume_paused_rta
                            and worker.world_cycle.task.get('start_requested')):
                        with worker.control:
                            if (data/'STOP').exists() or manager.emergency.is_set():
                                continue
                            worker.world_cycle.task['start_requested']['at'] = time.time()
                            worker.world_cycle.save()
                            worker.resume()
                        continue
                    if explicit:
                        worker.world_cycle.request_batch_start(30,new_batch=True)
                    logging.getLogger('rta_local').warning('%s saved user pause retained; no automatic resume',worker.id)
                    continue
                if worker.id in args.resume_paused_rta and worker.world_cycle.task.get('start_requested'):
                    manager.resume_worker(worker)
                    continue
                if explicit:
                    worker.world_cycle.request_batch_start(30,new_batch=True)
                else:
                    worker.world_cycle.request_batch_start(30)
                manager.resume_worker(worker)
            try:
                _start_overlays(root, config, manager)
            except Exception:
                logging.getLogger('rta_local').exception('overlay start failed (manager continues)')
            gui(manager)
        return
    with ProcessLock(data/'manager.lock'):
        if args.command=='resume':
            from tools.migrate_manager import finalize_migration
            with ProcessLock(config['legacy_manager_lock']):finalize_migration()
            (data/'STOP').unlink(missing_ok=True)
            for account in config['accounts']:
                ledger=data/'ledger.sqlite3'
                if ledger.exists():
                    store=Store(ledger);store.flag(account['id'],'manual_pause',False);store.db.close()
            print('Explicit stop cleared; start is still required.');return
        if (data/'STOP').exists():raise ValueError('Emergency stop is latched; run explicit resume before start')
        logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',
                            handlers=[logging.FileHandler(data/'runtime.log',encoding='utf8'),logging.StreamHandler()])
        # Hold the original manager lock too: two versions cannot issue input to
        # the same games. This never terminates or modifies the old manager.
        with ProcessLock(config['legacy_manager_lock']):
            from tools.migrate_manager import finalize_migration
            finalize_migration();LocalManager(root,config).run(args.accounts,args.matches)

if __name__=='__main__':main()
