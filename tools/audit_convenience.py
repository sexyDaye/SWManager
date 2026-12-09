"""Compare public APIs/settings against the old manager without starting either."""
import ast,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def api(path):
    result=set()
    def visit(nodes,prefix=''):
        for node in nodes:
            if isinstance(node,ast.ClassDef):
                result.add(prefix+node.name);visit(node.body,prefix+node.name+'.')
            elif isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                result.add(prefix+node.name)
    visit(ast.parse(path.read_text(encoding='utf-8-sig')).body)
    return result

def main(source):
    source=Path(source);missing=[];removed=[];same=[];changed=[]
    for old in (source/'swmanager').glob('*.py'):
        new=ROOT/'swmanager'/old.name
        if not new.exists():missing.append(old.name);continue
        absent=sorted(api(old)-api(new))
        if absent:removed.append({'module':old.name,'apis':absent})
        (same if old.read_bytes()==new.read_bytes() else changed).append(old.name)
    oldcfg=json.loads((source/'config.json').read_text(encoding='utf8'))
    newcfg=json.loads((ROOT/'manager-config.json').read_text(encoding='utf8'))
    retained={key:oldcfg.get(key)==newcfg.get(key) for key in ['kakao','remote_control','channel_notifications','report_interval_minutes']}
    account_settings={}
    for old in oldcfg['accounts']:
        new=next(a for a in newcfg['accounts'] if a['id']==old['id'])
        account_settings[old['id']]=all(old.get(k)==new.get(k) or
            (old['id']=='account1' and k=='activity_mode' and old.get(k)=='world_arena_only' and new.get(k)=='normal')
            or (old['id']=='account2' and k=='recharge' and old.get(k,{}).get('enabled') is False
                and new.get(k)=={**old[k],'enabled':True})
            for k in old if k not in {'serial','vm_config','world_arena_profile'})
    helpers={name:(ROOT/name).exists() for name in ['run.bat','run-manager.bat','connect_kakao.bat',
        '원격제어_설정.bat','충전화면_등록.bat','capture_recharge.py','diagnose.bat','setup.bat','tools/ngrok.exe']}
    result={'missing_modules':missing,'removed_public_apis':removed,'unchanged_modules':same,'changed_modules':changed,
            'settings_retained':retained,'account_settings_retained':account_settings,'convenience_helpers':helpers,
            'state_backend':'shared account-scoped data-runtime SQLite used by GUI and RTA launcher',
            'intentional_replacements':{'Windows pointer/focus/viewport':'MuMu per-instance capture/touch/serial binding',
                'daily 30-match refill':'request-scoped total 30, survives restart/date changes'},
            'user_authorized_changes':{'account1.activity_mode':'world_arena_only → normal; user requested all menus on 2026-11-03',
                'account2.recharge.enabled':'enabled by latest user request; 300 energy / 90 crystals below 100 energy',
                'recharge_min_crystals':newcfg.get('recharge_min_crystals')},
            'live_services_or_gameplay_started_by_audit':False}
    result['success']=not missing and not removed and all(retained.values()) and all(account_settings.values()) and all(helpers.values())
    (ROOT/'evidence/convenience-parity.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'success':result['success'],'unchanged_modules':len(same),'changed_modules':len(changed),
                      'missing_modules':missing,'removed_apis':removed,'settings_match':all(retained.values())}))

if __name__=='__main__':main(sys.argv[1])
