"""Cache only public SWARFARM game data, sequentially with bounded retries."""
import argparse,hashlib,json,time,urllib.request,urllib.error
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
ENDPOINTS=('monsters','skills','skill-effects','leader-skills','homunculus-skills')
BASE='https://swarfarm.com/api/v2/'

def fetch(url):
    parsed=urlparse(url)
    if parsed.scheme!='https' or parsed.netloc!='swarfarm.com' or not parsed.path.startswith('/api/v2/'):raise ValueError('invalid_public_pagination_url')
    for attempt in range(4):
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'SummonersLocalSkillCache/0.1 (personal offline cache)','Accept':'application/json'})
            with urllib.request.urlopen(req,timeout=40) as response:return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code not in (429,500,502,503,504) or attempt==3:raise
            delay=exc.headers.get('Retry-After','')
            time.sleep(min(120,int(delay)) if delay.isdigit() else 3*(attempt+1))
        except (TimeoutError,urllib.error.URLError):
            if attempt==3:raise
            time.sleep(3*(attempt+1))

def sync(destination):
    root=Path(destination);root.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    snapshot=root/'snapshots'/stamp;snapshot.mkdir(parents=True)
    manifest={'source':BASE,'fetched_at':datetime.now(timezone.utc).isoformat(),'snapshot':snapshot.name,'complete':False,'endpoints':{}}
    for endpoint in ENDPOINTS:
        rows=[];seen=set();url=BASE+endpoint+'/?page_size=100';page=0;total=None
        while url:
            if url in seen or page>=500:raise ValueError('pagination_loop')
            seen.add(url);data=fetch(url);page+=1
            if total is None:total=data['count']
            if data['count']!=total:raise ValueError('source_changed_during_download')
            rows.extend(data['results']);url=data.get('next')
            if page%10==0:print(endpoint,len(rows),'/',total,flush=True)
            time.sleep(.65)
        ids=[x['id'] for x in rows]
        if len(rows)!=total or len(set(ids))!=len(rows):raise ValueError('incomplete_or_duplicate_'+endpoint)
        raw=json.dumps(rows,ensure_ascii=False,separators=(',',':')).encode()
        (snapshot/(endpoint+'.json')).write_bytes(raw)
        manifest['endpoints'][endpoint]={'count':len(rows),'sha256':hashlib.sha256(raw).hexdigest(),'pages':page}
        print('completed',endpoint,len(rows),flush=True)
    monsters=json.loads((snapshot/'monsters.json').read_text(encoding='utf8'));skills=json.loads((snapshot/'skills.json').read_text(encoding='utf8'));ids={s['id'] for s in skills}
    missing=sorted({i for m in monsters for i in m['skills'] if i not in ids})
    if missing:raise ValueError('missing_skill_references:'+str(missing))
    manifest['complete']=True
    (snapshot/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    temp=root/'current.json.tmp';temp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8');temp.replace(root/'current.json')
    print('published',snapshot,flush=True)
    return snapshot

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',default='data-reference/swarfarm');args=p.parse_args();sync(args.output)
