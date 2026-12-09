"""One-time local settings and SQLite snapshot migration; source DBs are read-only."""
import hashlib,json,sqlite3,sys
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def migrate(source):
    source=Path(source).resolve();destination=ROOT/'manager-config.json'
    if destination.exists():raise ValueError('Migration already exists; refusing to overwrite local settings')
    config=json.loads((source/'config.json').read_text(encoding='utf8'))
    transport=json.loads((ROOT/'rta-config.json').read_text(encoding='utf8'))
    config['input_backend']='mumu_direct';config['adb_executable']=transport['adb_executable']
    config['data_dir']='data-runtime';config['mumu']={'frame_max_age_seconds':2}
    config['recharge_min_crystals']=2000
    for account in config['accounts']:
        if account['id']=='account1':account['activity_mode']='normal'
        if account['id']=='account2':account.setdefault('recharge',{})['enabled']=True
        binding=next((a for a in transport['accounts'] if a['id']==account['id']),None)
        if binding:
            account.update(serial=binding['serial'],vm_config=binding['vm_config'],world_arena_profile=binding['world_arena_profile'])
    data=ROOT/'data-runtime';data.mkdir(exist_ok=True)
    snapshots=[]
    for name in ['ledger.sqlite3','world-arena.sqlite3','remote.sqlite3']:
        old=source/'data-windows'/name;new=data/name
        if new.exists():raise ValueError('Runtime database already exists; migration requires a fresh destination')
        if not old.is_file():continue
        reader=sqlite3.connect(old.as_uri()+'?mode=ro',uri=True);writer=sqlite3.connect(new)
        try:reader.backup(writer)
        finally:writer.close();reader.close()
        snapshots.append({'name':name,'method':'SQLite backup from mode=ro source','sha256':hashlib.sha256(new.read_bytes()).hexdigest()})
    destination.write_text(json.dumps(config,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    summary={'source':str(source),'destination':str(ROOT),'settings_retained':True,'credentials_exported':False,
             'source_mutated':False,'databases':snapshots,'backend':'mumu_direct','manager_started':False}
    (ROOT/'evidence/settings-migration.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'settings_migrated':True,'database_snapshots':len(snapshots),'manager_started':False}))

def finalize_migration():
    """Call only while both old and new manager locks are held, before first run."""
    marker=ROOT/'data-runtime/MIGRATION_FINALIZED'
    report=ROOT/'evidence/settings-migration.json'
    if marker.exists() or not report.exists():return
    source=Path(json.loads(report.read_text(encoding='utf8'))['source'])/'data-windows'
    for name in ['ledger.sqlite3','world-arena.sqlite3','remote.sqlite3']:
        original=source/name;destination=ROOT/'data-runtime'/name
        if not original.exists():continue
        reader=sqlite3.connect(original.as_uri()+'?mode=ro',uri=True)
        writer=sqlite3.connect(destination)
        try:reader.backup(writer)
        finally:writer.close();reader.close()
    marker.write_text(datetime.now(timezone.utc).isoformat()+'\n',encoding='utf8')

if __name__=='__main__':migrate(sys.argv[1])
