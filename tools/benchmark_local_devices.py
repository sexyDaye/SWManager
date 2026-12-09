"""Read-only device transport timing. No input, matchmaking, or screenshots saved."""
import concurrent.futures,json,sys,threading,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from rta_local.device import MuMuDevice

def main():
    config=json.loads((ROOT/'rta-config.json').read_text(encoding='utf8'))
    devices={};connection_errors={}
    for account in config['accounts']:
        device=MuMuDevice(config['adb_executable'],account['vm_config'],account['serial'],threading.Event(),timeout=5)
        try:device.connect();devices[account['id']]=device
        except Exception as exc:connection_errors[account['id']]=type(exc).__name__+': '+str(exc)
    def probe(account):
        result={'account':account['id'],'serial':account['serial'],'input_count':0}
        try:
            if account['id'] in connection_errors:raise RuntimeError(connection_errors[account['id']])
            device=devices[account['id']];times=[]
            for _ in range(3):
                before=time.perf_counter();image=device.capture();times.append(round((time.perf_counter()-before)*1000,1))
            result.update(size=list(image.size),capture_ms=times,success=True)
        except Exception as exc:result.update(success=False,error=type(exc).__name__+': '+str(exc))
        return result
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(probe,config['accounts']))
    output={'read_only':True,'accounts':results,'game_input_sent':False}
    (ROOT/'evidence/device-readonly-benchmark.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(output,ensure_ascii=False))

if __name__=='__main__':main()
